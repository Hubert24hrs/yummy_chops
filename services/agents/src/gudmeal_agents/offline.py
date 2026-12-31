"""Yummy offline: a deterministic, rule-based stand-in for the LLM.

Used when no Gemini key is configured (and usable as an emergency fallback). It implements the same ModelFactory
protocol as Gemini, so it runs inside the normal graph — guard → router → agent ⇄ tools — and every action still
goes through tool validation, role permissions, rate limits, audit and the in-app approval screen. It never invents
prices: all numbers in its replies are copied from tool results.

Language: replies fully in English or Nigerian Pidgin; for Igbo, Yoruba and Hausa it greets and acknowledges in the
customer's language and gives details in English (full multilingual conversation needs the Gemini model).
"""

from __future__ import annotations

import json
import re
import unicodedata
import uuid
from typing import Any, Literal

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage

from .agents import HAS_PAID, HOW_TO_PAY, MY_REQUEST, PROBLEMS, SHARES, TEAM_ASKS, RouteDecision
from .tools.customer import order_name

Lang = Literal["en", "pcm", "ig", "yo", "ha"]

# ------------------------------------------------------------------------------------------------ language
_LANG_MARKERS: dict[Lang, re.Pattern[str]] = {
    "ig": re.compile(
        r"\b(biko|ndewo|kedu|nri|achoro|daalu|ego ole|nwanne|ehee|nyere m|ka m|were ya|wepu ya|kagbuo)\b"
    ),
    "yo": re.compile(
        r"\b(e jowo|ejowo|jowo|bawo|ekaaro|e kaaro|ekasan|ounje|mo fe|mo n fe|e se|oluwa|e kaabo|mo gba|yo o kuro|"
        r"fagile)\b"
    ),
    "ha": re.compile(
        r"\b(sannu|don allah|nagode|ina kwana|abinci|ina so|ina son|yaya|wallahi|na yarda|a cire|a soke)\b"
    ),
    "pcm": re.compile(
        r"\b(abeg|wetin|dey|una|wahala|oya|sef|abi|how far|make i|i wan|wan|no be|don|chop|wey|dem|sabi|"
        r"how i (?:go|fit)|i fit pay|e reach|(?:take|comot|cancel) am)\b"
    ),
}


def plain(text: str) -> str:
    """Lower-case ASCII folding (drops accents) so 'Ẹ jọ̀wọ́' matches 'e jowo'."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def detect_language(text: str) -> Lang:
    p = plain(text)
    scores = {lang: len(rx.findall(p)) for lang, rx in _LANG_MARKERS.items()}
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] else "en"


GREETING: dict[Lang, str] = {
    "en": "Hi{name}! I'm Yummy, your Yummy Chops assistant.",
    "pcm": "How far{name}! Na me be Yummy, your Yummy Chops paddy.",
    "ig": "Ndewo{name}! Abụ m Yummy.",
    "yo": "Ẹ n lẹ{name}! Èmi ni Yummy.",
    "ha": "Sannu{name}! Ni ne Yummy.",
}
ACK: dict[Lang, str] = {"en": "", "pcm": "", "ig": "Ọ dị mma. ", "yo": "Ó dáa. ", "ha": "To, shi ke nan. "}
SORRY: dict[Lang, str] = {
    "en": "Sorry, ",
    "pcm": "Sorry o, ",
    "ig": "Ndo, ",
    "yo": "Ẹ má bínú, ",
    "ha": "Yi haƙuri, ",
}
ENGLISH_NOTE = " (I'll reply in English for now.)"
# When something of an order is sold out: what to say for each choice. Yummy tells the words in the customer's language, and
# understands those of every language (`chosen`).
ANSWER_WORDS: dict[Lang, dict[str, str]] = {
    "en": {"accept": "take it", "remove": "leave it out", "cancel_order": "cancel the order"},
    "pcm": {"accept": "take am", "remove": "comot am", "cancel_order": "cancel am"},
    "ig": {"accept": "were ya", "remove": "wepụ ya", "cancel_order": "kagbuo order m"},
    "yo": {"accept": "mo gbà á", "remove": "yọ ọ́ kúrò", "cancel_order": "fagilé order mi"},
    "ha": {"accept": "na yarda", "remove": "a cire shi", "cancel_order": "a soke oda"},
}

T: dict[str, dict[str, str]] = {
    "intro": {
        "en": "I can find food, groceries, market foodstuff and beauty products, plan a meal within "
        "your budget, send packages across Lagos and "
        "Enugu, track your orders and tell you how much you've spent. What would you like?",
        "pcm": "I fit find better food, groceries, market foodstuff and beauty things for you, plan "
        "food wey go fit your budget, send package for "
        "Lagos and Enugu, track your order, and tell you how much you don spend. Wetin you wan do?",
    },
    "services": {
        "en": "Here's what Yummy Chops does in Lagos and Enugu:",
        "pcm": "See wetin Yummy Chops dey do for Lagos and Enugu:",
    },
    "coming_soon": {"en": "Coming soon: {items}.", "pcm": "E dey come soon: {items}."},
    # Pharmacies wait for a licence (ADR-0036), so no other text here names them.
    "pharmacy_soon": {
        "en": "Pharmacies are coming soon on Yummy Chops, so I can't order medicines for you yet. If you need one now, "
        "please go to a pharmacy near you.",
        "pcm": "Pharmacy dey come soon for Yummy Chops, so I no fit order medicine for you yet. If you need am now, abeg go "
        "pharmacy wey dey near you.",
    },
    "totals": {
        "en": "You've paid for {orders} on Yummy Chops: {total} in total ({month} this month).",
        "pcm": "You don pay for {orders} for Yummy Chops, total na {total} ({month} this month).",
    },
    "totals_none": {
        "en": "You haven't placed any orders yet. Shall I find you something nice?",
        "pcm": "You never order anything yet. Make I find something sweet for you?",
    },
    "favourite": {"en": "Your favourite: {name}.", "pcm": "Your favourite na {name}."},
    "refunded": {"en": "Refunds received: {amount}.", "pcm": "Refund wey you don collect: {amount}."},
    "plans": {
        "en": "Here's what fits your budget:",
        "pcm": "See wetin fit your budget:",
    },
    "plans_pick": {
        "en": "Reply 'plan 1' (or 2, 3) and I'll order it for you.",
        "pcm": "Reply 'plan 1' (or 2, 3) make I order am for you.",
    },
    "plans_none": {
        "en": "I couldn't build a meal within that budget right now.",
        "pcm": "I no fit arrange food wey fit that budget now.",
    },
    "draft": {
        "en": "Order {code} from {restaurant}: {items}. Total {total} (delivery {delivery}, service {service}, VAT "
        "{vat}). Say 'confirm' and I'll create your secure payment link.",
        "pcm": "Your order {code} from {restaurant} don ready: {items}. Total na {total} (delivery {delivery}, "
        "service {service}, VAT {vat}). Talk 'confirm' make I bring the payment link.",
    },
    "paylink": {
        "en": "Here's your secure payment link for {amount}. Yummy Chops starts your order as soon as the payment is "
        "verified.",
        "pcm": "Correct! Na your secure payment link be this for {amount}. Once the payment land, we go start your "
        "order.",
    },
    "declined": {"en": "No problem, I haven't done it.", "pcm": "No wahala, I no do am."},
    # The order was made to be shown. It ends with its time to pay.
    "not_paid": {
        "en": "No problem, nothing was charged. The order waits under Orders: you can still pay for it there, and it ends "
        "by itself if you don't.",
        "pcm": "No wahala, nobody charge you. The order dey wait under Orders: you fit still pay am there, and e go end by "
        "itself if you no pay.",
    },
    "found": {"en": "Here's what I found:", "pcm": "See wetin I find:"},
    "found_none": {
        "en": "I couldn't find that. Try another name, or browse Order Food, Beauty & Skin Care, Shop & Groceries or Buy "
        "Foodstuff.",
        "pcm": "I no see am o. Try another name, or check Order Food, Beauty & Skin Care, Shop & Groceries or Buy Foodstuff.",
    },
    "found_next": {
        "en": "Open the store to add items to your cart.",
        "pcm": "Open the store make you add am to your cart.",
    },
    "only_sold_out": {
        "en": "Sold out right now: {what}. Tell me what else you would like, and I'll look for it.",
        "pcm": "E don finish for now: {what}. Tell me another thing wey you want, make I find am.",
    },
    # Why a shop takes no orders comes in the words of the apps.
    "takes_orders": {"en": "taking orders now", "pcm": "dey take order now"},
    "shop_unknown": {
        "en": "I couldn't find a shop with that name near you. Check the name and ask me again.",
        "pcm": "I no see any shop with that name near you. Check the name, then ask me again.",
    },
    "favourites": {"en": "Your favourite shops:", "pcm": "Your favourite shops:"},
    "favourites_none": {
        "en": "You haven't saved a favourite shop yet. Tap the heart on a shop's page, then you can ask me for it here.",
        "pcm": "You never save any favourite shop. Tap the heart for the shop page, then you fit ask me for am here.",
    },
    "favourites_far": {
        "en": "None of your favourite shops is near your address.",
        "pcm": "None of your favourite shops dey near your address.",
    },
    "not_in_it": {"en": "Not sold any more: {what}.", "pcm": "Dem no dey sell am again: {what}."},
    "status": {"en": "{what}: {label}.", "pcm": "Your {what}: {label}."},
    "eta": {"en": "It should arrive about {time}.", "pcm": "E go reach about {time}."},
    "ready": {"en": "It should be ready about {time}.", "pcm": "E go ready about {time}."},
    "late": {
        "en": "Sorry, that is later than the {time} we promised.",
        "pcm": "Sorry o, e don pass the {time} wey we promise.",
    },
    "rider": {"en": "Your rider is {name}.", "pcm": "Your rider na {name}."},
    "rider_outside": {
        "en": "The rider is outside. Give them your delivery code when you have your order.",
        "pcm": "The rider don reach outside. Give am your delivery code when you don collect your order.",
    },
    "rider_at_drop_off": {
        "en": "The rider is at the drop-off. Whoever gets the package gives them the delivery code.",
        "pcm": "The rider don reach the drop-off. Person wey collect the package go give am the delivery code.",
    },
    "pay_order": {
        "en": "You can pay on the page of your order.",
        "pcm": "You fit pay for the page of your order.",
    },
    "pay_group": {
        "en": "Everybody pays their own share, on the page of the group order.",
        "pcm": "Everybody go pay their own share, for the page of the group order.",
    },
    "cancel_hint": {"en": "To cancel, say 'cancel it'.", "pcm": "If you wan cancel am, talk 'cancel it'."},
    "keep_waiting": {
        "en": "We keep looking for a rider and will tell you.",
        "pcm": "We still dey find rider, we go tell you.",
    },
    # Something of the order is sold out, and the customer chooses. What is wrong is said in the API's own words.
    "choose": {"en": "Please choose. {text}", "pcm": "Abeg choose. {text}"},
    "shop_says": {"en": "The shop says: “{note}”.", "pcm": "The shop talk say: “{note}”."},
    "may_contain": {
        "en": "Careful, contains or may contain: {what}.",
        "pcm": "Careful o, e get or e fit get: {what}.",
    },
    "leave_out": {"en": "Leave it out", "pcm": "Comot am"},
    "money_back": {"en": "{amount} back", "pcm": "{amount} go come back"},
    "choose_how": {"en": "Say the number, or {words}.", "pcm": "Talk the number, or {words}."},
    "choose_by": {
        "en": "Please answer by {time}. Without an answer {then}.",
        "pcm": "Abeg answer before {time}. If you no answer, {then}.",
    },
    "then_off": {
        "en": "it comes off the order and is refunded",
        "pcm": "e go comot from the order and the money go come back",
    },
    "then_cancelled": {
        "en": "the whole order is cancelled and refunded",
        "pcm": "we go cancel the whole order and all the money go come back",
    },
    "choose_next": {
        "en": "After this there is more to choose: {texts}",
        "pcm": "After this one, e remain to choose: {texts}",
    },
    "still_open": {"en": "It still needs your answer.", "pcm": "E still dey wait for your answer."},
    "receipt": {
        "en": "The receipt is on the page of the order. Tap the button below.",
        "pcm": "The receipt dey for the order page. Tap the button wey dey below.",
    },
    "for_the_rider": {
        "en": "You can write that for the rider on your order's page. Tap the button below.",
        "pcm": "You fit write am for the rider for your order page. Tap the button wey dey below.",
    },
    "no_cancel": {
        "en": "It can no longer be cancelled here. Write to us in the Support tab if something is wrong with it.",
        "pcm": "E no fit cancel again for here. If e get any problem, write us for the Support tab.",
    },
    "no_orders": {"en": "You don't have any orders yet.", "pcm": "You never get any order yet."},
    "parcel": {
        "en": "To send a package, tap the button and fill in pickup and drop-off. You'll see the exact price before "
        "you pay.",
        "pcm": "To send package, tap the button, fill pickup and drop-off. You go see the correct price before you "
        "pay.",
    },
    "support": {
        "en": "You can reach Yummy Chops support {ways} ({hours}). Or chat with our team in the Support tab.",
        "pcm": "You fit reach Yummy Chops support {ways} ({hours}). Or chat with our team for the Support tab.",
    },
    # Only the contacts that exist are listed (the API leaves the others empty), joined with "or".
    "support_whatsapp": {"en": "on WhatsApp {v}", "pcm": "for WhatsApp {v}"},
    "support_phone": {"en": "by phone on {v}", "pcm": "for phone {v}"},
    "support_email": {"en": "by email at {v}", "pcm": "for email {v}"},
    "support_tab_only": {
        "en": "Chat with our team in the Support tab: a person replies in the app.",
        "pcm": "Chat with our team for the Support tab: person go reply you for the app.",
    },
    "support_placeholder": {
        "en": "More ways to reach us are coming soon, so the Support tab is the fastest way to reach a person.",
        "pcm": "More ways to reach us dey come soon, so Support tab na the fastest way to reach person.",
    },
    "tell_us": {
        "en": "If something was wrong with an order, tell me what it was, and I can send it to our team.",
        "pcm": "If something do any of your orders, tell me wetin happen, make I send am to our team.",
    },
    # Requests to our team. When we answer, how one stands and what our team wrote are the API's words.
    "to_our_team": {
        "en": "Sorry about that. Shall I send this to our team? It is about {what} ({placed}): "
        "“{words}”. Say 'yes' and I send it. To choose the exact things or add photos, tap the button and then 'Report a "
        "problem'.",
        "pcm": "Sorry o. Make I send this one to our team? Na about {what} ({placed}): “{words}”. Talk "
        "'yes' make I send am. If you wan choose the exact things or add photos, tap the button, then 'Report a problem'.",
    },
    "request_sent": {
        "en": "Sent to our team. Your number is {reference}.",
        "pcm": "I don send am to our team. Your number na {reference}.",
    },
    "request_follow": {
        "en": "You can follow it in the Support tab.",
        "pcm": "You fit follow am for the Support tab.",
    },
    "request": {"en": "{reference}, {about}: {status}.", "pcm": "{reference}, {about}: {status}."},
    "about_order": {"en": "{about} (order {code})", "pcm": "{about} (order {code})"},
    "team_wrote": {"en": "Our team wrote: “{text}”.", "pcm": "Our team write: “{text}”."},
    "request_more": {
        "en": "To answer us or add a photo, open the Support tab.",
        "pcm": "If you wan answer us or add photo, open the Support tab.",
    },
    "requests_none": {
        "en": "You haven't sent our team a request yet. Tell me what went wrong and I can send one.",
        "pcm": "You never send our team any request. Tell me wetin happen, make I send am.",
    },
    "never_came": {
        "en": "If it never reached you, tap the button and then 'I did not receive this order' (a package: 'My package did not "
        "arrive'). Our team looks into it at once.",
        "pcm": "If e never reach you, tap the button, then 'I did not receive this order' (package: 'My package did not "
        "arrive'). Our team go check am sharp sharp.",
    },
    "nearby": {
        "en": "Places that deliver to {near} ({order}):",
        "pcm": "See places wey fit deliver reach {near} ({order}):",
    },
    "nearby_none": {
        "en": "I couldn't find a place that delivers to {near} with that. Try allowing more time or another cuisine.",
        "pcm": "I no see place wey fit deliver reach {near} with that one. Try give am more time or another food.",
    },
    "nearby_note": {
        "en": "Times and delivery fees are estimates; checkout shows the exact price.",
        "pcm": "The time and delivery fee na estimate; checkout go show the correct price.",
    },
    "button": {"en": "Tap the button below.", "pcm": "Tap the button wey dey below."},
    "allergies": {
        "en": "Save your allergies in your profile: whatever I order for you is then checked against them. Tap the button "
        "below.",
        "pcm": "Save your allergies for your profile: I go dey check everything wey I order for you with am. Tap the button "
        "wey dey below.",
    },
    "pay": {
        "en": "Orders are paid by card, bank transfer or USSD on a secure payment page. Yummy Chops starts your order as "
        "soon as the payment is verified.",
        "pcm": "You go pay for your order with card, bank transfer or USSD for one secure payment page. Once the payment "
        "land, we go start your order.",
    },
    "buyer_pays": {
        "en": "Ask your buyer to pay you directly: the rider only carries the package. You pay for the delivery by card, "
        "bank transfer or USSD on a secure payment page.",
        "pcm": "Make your buyer pay you directly: na only the package rider dey carry. You go pay for the delivery with "
        "card, bank transfer or USSD for one secure payment page.",
    },
    "payment_in": {
        "en": "Your payment is confirmed. You don't need to pay again.",
        "pcm": "Your payment don enter. No need to pay again.",
    },
    "payment_waits": {
        "en": "Your payment is not confirmed yet. If your bank took the money, don't pay again: we are checking it, and our "
        "team in the Support tab can help.",
        "pcm": "Your payment never confirm. If your bank don take the money, no pay again: we dey check am, and our team for "
        "the Support tab fit help you.",
    },
    # How a refund is getting on comes from the API, word for word.
    "refund_of": {"en": "Refund of {amount}: {text}", "pcm": "Refund of {amount}: {text}"},
    "refund_none": {
        "en": "I don't see a refund on your latest orders. If you paid a share of a group order, its refund is on the page of "
        "that group order. Our message under Notices opens it.",
        "pcm": "I no see any refund for your latest orders. If na your share of group order you pay, the refund dey the page "
        "of that group order. Our message for Notices go open am.",
    },
    "refund_unread": {
        "en": "I can't see how your refund is getting on right now. Please ask me again in a moment.",
        "pcm": "I no fit see how your refund dey go now. Abeg ask me again small time.",
    },
    "bank_details_now": {
        "en": "Tap the button to open your order, then 'Add bank details'. Please don't send your account number here.",
        "pcm": "Tap the button make you open your order, then 'Add bank details'. Abeg no send your account number for here.",
    },
    "bank_details_later": {
        "en": "When a refund needs your bank account, the page of the order asks for it. Please don't send it here.",
        "pcm": "If refund need your bank account, the page of the order go ask you. Abeg no send am for here.",
    },
    "paid_once": {
        "en": "I only see one payment for {what}. If your bank took the money twice, our team can look into it.",
        "pcm": "Na only one payment I see for {what}. If your bank take the money two times, our team fit check am.",
    },
    "payment_came": {"en": "Your payment of {amount} came in.", "pcm": "Your payment of {amount} don enter."},
    "payment_failed": {
        "en": "That payment did not go through. If your bank took the money all the same, don't pay again: your order updates "
        "by itself when it arrives. Otherwise you can try again on the page of your order.",
        "pcm": "That payment no go through. If your bank still take the money, no pay again: your order go update by itself "
        "when e enter. If not, you fit try again for the page of your order.",
    },
    "payment_checked": {
        "en": "We received a payment that does not match this order, so our team is looking at it. Please do not pay again.",
        "pcm": "We don receive one payment wey no match this order, so our team dey check am. Abeg no pay again.",
    },
    "refund": {
        "en": "Refunds go back the way you paid. How fast depends on your bank: it can take up to 10 working days.",
        "pcm": "Refund dey go back the way you take pay. E depend on your bank: e fit take up to 10 working days.",
    },
    "waybill_routes": {
        "en": "From {origin} we send packages to:",
        "pcm": "From {origin} we dey send package go:",
    },
    "waybill_book": {
        "en": "Prices are from-prices; the app shows your exact total. Tap the button to book.",
        "pcm": "Na from-price be dis; the app go show your correct total. Tap the button make you book.",
    },
    "waybill_track": {
        "en": "Waybill {code} ({route}): {status}. Expected {eta}.",
        "pcm": "Waybill {code} ({route}): {status}. E go reach {eta}.",
    },
    "waybill_done": {
        "en": "Waybill {code} ({route}): {status}.",
        "pcm": "Waybill {code} ({route}): {status}.",
    },
    "waybill_collect": {"en": "Collect it at {place}.", "pcm": "Make dem collect am for {place}."},
    "waybill_none": {"en": "You don't have any waybills yet.", "pcm": "You never send any waybill yet."},
    "plus_member": {
        "en": "You're a Yummy Chops Plus member until {until}. We remind you once before it ends. To renew, you pay "
        "again by card, bank transfer or USSD. You've saved {saved} so far.",
        "pcm": "You be Yummy Chops Plus member till {until}. We go remind you once before e end. To renew, you go pay "
        "again with card, bank transfer or USSD. You don save {saved} so far.",
    },
    "plus_join": {
        "en": "Yummy Chops Plus costs {price}. You pay by card, bank transfer or USSD, and get:",
        "pcm": "Yummy Chops Plus na {price}. You go pay with card, bank transfer or USSD, then you go get:",
    },
    "plus_tap": {"en": "Tap the button to join.", "pcm": "Tap the button make you join."},
    "plus_off": {
        "en": "Yummy Chops Plus isn't available right now.",
        "pcm": "Yummy Chops Plus no dey available now.",
    },
    "rewards_points": {
        "en": "You have {points} Yummy points (worth {worth}). You earn {rate}.",
        "pcm": "You get {points} Yummy points (e worth {worth}). You dey earn {rate}.",
    },
    "rewards_ready": {
        "en": "You can turn {points} points into vouchers now on the Rewards screen ({rule}).",
        "pcm": "You fit change {points} points to voucher now for Rewards screen ({rule}).",
    },
    "rewards_next": {
        "en": "{left} more points to your next {worth} voucher.",
        "pcm": "{left} more points remain for your next {worth} voucher.",
    },
    "rewards_referral": {"en": "Your referral code is {code}.", "pcm": "Your referral code na {code}."},
    "rewards_vouchers": {"en": "Your vouchers:", "pcm": "Your vouchers:"},
    "group_none": {
        "en": "You're not in any group orders right now. Open a Food or Beauty store and tap 'Order with "
        "friends', then share the code. Everybody can pay their own share.",
        "pcm": "You no dey any group order now. Open one Food or Beauty store, tap 'Order with friends', then "
        "share the code. Everybody fit pay their own share.",
    },
    "group_list": {"en": "Your group orders:", "pcm": "Your group orders:"},
    "also": {"en": "Also going on:", "pcm": "These ones too still dey go on:"},
    "group_owed": {
        "en": ", {rest} to go by {time} (not paid yet: {who})",
        "pcm": ", {rest} remain, make una pay before {time} (wey never pay: {who})",
    },
    "later": {
        "en": "What I order for you is made right away. For another time or day, open the shop and choose 'Schedule' at "
        "checkout.",
        "pcm": "Anything wey I order for you, dem go start am now now. For another time or day, open the shop and choose "
        "'Schedule' for checkout.",
    },
    # For our own people (`TEAM_ASKS`).
    "team_not_yours": {
        "en": "Your role doesn't show you that. Somebody from operations can look it up in the Command Centre.",
        "pcm": "Your role no dey show you that one. Person from operations fit check am for the Command Centre.",
    },
    "team_today": {
        "en": "Orders today: {orders}, going on now: {active}. Riders online: {online}, on a delivery: {busy}.",
        "pcm": "Orders today: {orders}, wey dey go on now: {active}. Riders wey dey online: {online}, wey dey deliver: {busy}.",
    },
    "team_waits": {"en": "Waiting for us: {what}.", "pcm": "Wetin dey wait for us: {what}."},
    "team_nothing_waits": {"en": "Nothing waits for us.", "pcm": "Nothing dey wait for us."},
    "team_no_rider": {
        "en": "Orders without a rider: {orders}.",
        "pcm": "Orders wey never get rider: {orders}.",
    },
    "team_alerts": {"en": "Open alerts: {counts}.", "pcm": "Alerts wey still open: {counts}."},
    "team_no_alerts": {"en": "There are no open alerts.", "pcm": "No alert dey open."},
    "team_refunds": {
        "en": "Refunds to decide: {to_decide}. Need bank details: {need_bank_details}. Did not go through: "
        "{did_not_go_through}. On their way: {on_their_way}.",
        "pcm": "Refunds wey we go decide: {to_decide}. Wey need bank details: {need_bank_details}. Wey no go through: "
        "{did_not_go_through}. Wey dey on the way: {on_their_way}.",
    },
    "team_requests": {
        "en": "Open requests: {count}. Overdue: {overdue}. Passed on: {passed_on}. With nobody yet: {with_nobody}.",
        "pcm": "Requests wey still open: {count}. Wey don late: {overdue}. Wey dem pass on: {passed_on}. Wey nobody never "
        "take: {with_nobody}.",
    },
    "team_no_request": {
        "en": "I couldn't find a request with that number.",
        "pcm": "I no see any request with that number.",
    },
    "team_riders": {"en": "Riders online: {online}.", "pcm": "Riders wey dey online: {online}."},
    "team_customer": {
        "en": "The customer of order {code}. Orders: {orders}, completed: {completed}, called off by them: {called_off}.",
        "pcm": "The customer of order {code}. Orders: {orders}, complete: {completed}, wey dem cancel by themself: {called_off}.",
    },
    "team_blocked": {
        "en": "They are blocked since {since}: {why}",
        "pcm": "We don block them since {since}: {why}",
    },
    "team_not_blocked": {"en": "They are not blocked.", "pcm": "We never block them."},
    "team_shop": {"en": "{shop} ({area}), last {days} days:", "pcm": "{shop} ({area}), last {days} days:"},
    "unknown": {
        "en": "I didn't quite get that. You can ask me for food, groceries, market foodstuff, beauty "
        "products, package delivery, your order status "
        "or how much you've spent.",
        "pcm": "I no too understand. You fit ask me for food, groceries, market foodstuff, beauty "
        "things, package delivery, your order status or "
        "how much you don spend.",
    },
    # For those who don't ask as a customer: what Yummy knows here, and where the rest is.
    "unknown_shop": {
        "en": "I can't help with that here right now. Your orders, your menu and your figures are in the partner dashboard.",
        "pcm": "I no fit help with that one for here now. Your orders, your menu and your figures dey for the partner dashboard.",
    },
    "unknown_team": {
        "en": "I didn't quite get that. You can ask me about {what}. The rest is in the Command Centre.",
        "pcm": "I no too understand. You fit ask me about {what}. The rest dey for the Command Centre.",
    },
    "unknown_figures": {
        "en": "I can't help with that here right now. What our team works with is in the Command Centre.",
        "pcm": "I no fit help with that one for here now. Wetin our team dey use dey for the Command Centre.",
    },
    "error": {"en": "{message}", "pcm": "{message}"},
}
#: What the rule-based mode can tell our own people, each as far as their role goes, in words that it understands.
_TEAM_MAY_ASK = {
    "get_admin_overview": "how the platform is doing",
    "list_open_alerts": "open alerts",
    "list_pending_refunds": "refunds that wait",
    "list_open_tickets": "open requests",
    "get_available_riders": "riders online",
    "get_customer_figures": "a customer (with the code of an order)",
    "get_shop_record": "how a shop is doing (with its name)",
}


def how_many(n: int, thing: str = "order") -> str:
    return f"{n} {thing}{'' if n == 1 else 's'}"


def say(key: str, lang: Lang, **kw: Any) -> str:
    variants = T[key]
    text = variants["pcm"] if lang == "pcm" else variants["en"]
    return text.format(**kw)


# ------------------------------------------------------------------------------------------------ intents
_YES = re.compile(
    r"^((yes|yeah|yep|yup|ok(ay)?|sure|go ahead|do it|proceed|confirm|place (it|the order)|order (it|am)|oya|"
    r"abeg do am|ehen|i agree|let'?s go|e se|ese|nagode|daalu)\b|(pay( now| it| for it)?|biko)\W*$)"
)
_NO = re.compile(
    r"^((biko|abeg|please|ok(ay)?|oya)[, ]+)?(no|nope|cancel( that| it)?|don'?t|do not|leave it|forget it|no be am|"
    r"no need)\b"
)
_PLAN_PICK = re.compile(
    r"\b(?:plan|option|number)\s*[-#]?\s*(\d)\b|\bthe (first|second|third) (one|option|plan)\b"
)
_ORDER_NOW = re.compile(r"\b(order (it|am|for me|now)|place (the |an |my )?order|buy it|book it|and order)\b")
_TOTALS = re.compile(
    r"\b(total|totals|spent|spend|spending|how much (have|did) i|i don spend|my (order )?history|summary|ego ole)\b"
)
_SERVICES = re.compile(
    r"\b(services?|what (do|can) (you|yummy ?chops?) (do|offer|sell)|wetin (una|you) dey (do|sell)|what you offer|"
    r"what do you offer)\b"
)
# "I don't want to cancel", "no cancel am".
_NOT_CANCEL = r"\b(don'?t|do not|not|no|never)( (want|wan|dey|go|to))* cancel\b"
# Plus, group orders and waybills have their own screens.
_CANCEL = re.compile(
    rf"^(?!.*{_NOT_CANCEL}).*\b(cancel|kagbuo|fagile|fagi le|a soke)\b"
    r"(?!.*\b(plus|membership|subscription|group)\b)",
    re.S,
)
_CANCEL_ORDER = re.compile(r"\bcancel (my |our |the |this |that )?(last |latest )?order\b")
# "Order the same again", "repeat my last order", "abeg give me my usual".
_AGAIN = re.compile(
    r"\bre-?order\b|\b(order|buy|give me|send me) (it|that|this|am|(the )?same( \w+)?|my last( \w+)?)( one)? again\b|"
    r"\bsame (order|thing|food|one)? ?(again|as (before|last time|yesterday))\b|\brepeat (my |the |that )?(last )?order\b|"
    r"\bmy usual\b"
)
# "Is Jollof Junction open?", "Mama Put dey open?": the name of a shop, not "my order", "it" or a whole service.
_IS_IT_OPEN = re.compile(
    r"^((please|abeg|biko|ok(ay)?|so|and|but|hi|hello)[, ]+)*((is|are|na) )?(the )?"
    r"(?!(is|are|na|my|your|our|its?|e|they|dem|you|una|we|i|there|this|that|any\w*|some\w*|all|which|what|when|who|how|why|"
    r"can|do|does)\b)(?P<shop>[a-z0-9][a-z0-9&'. -]{1,48}?),? ((still|dey|don|is|even|now) )*"
    r"(open(ed)?|closed?|taking orders?|take orders?|accepting orders?)( (now|today|tonight|yet|or (closed?|open)|right now|at the moment))*\W*$"
)
_NO_SHOP = frozenset(
    "restaurant restaurants shop shops store stores kitchen kitchens place places food account app order request ticket gate "
    "door road".split()
)
_FAVOURITES = re.compile(
    r"\bmy (saved |liked )?fav(e|ou?rite)s\b|"
    r"\bmy (saved|liked|fav(e|ou?rite)) (shops?|restaurants?|places?|stores?|kitchens?|vendors?|spots?)\b|"
    r"\b(shops?|restaurants?|places?) (that |wey )?i (don )?(saved?|liked?)\b"
)
# Answers when something of an order is sold out (`chosen`). "Take it out" and "take it off" leave it out.
_CHOICE = re.compile(
    r"^\W*(?:(?:option|number|no\.?|choice) *)?([1-3])\W*$|^\W*the (first|second|third)( (one|option|choice))?\W*$"
)
_LEAVE_OUT = re.compile(
    r"\bleave out\b|\b(leave|take) (it|that|them|am|the \w+( \w+)?) (out|off)\b|"
    r"\b(remove|comot|drop|skip) (it|that|them|am)\b|\bwithout (it|them|am)\b|"
    r"\bwepu ya\b|\byo o? ?kuro\b|\ba cire\b"
)
_LEAVE = re.compile(r"\b(leave|remove|comot|drop|skip|without)\b")
_TAKE_IT = re.compile(
    r"\b(take|accept|bring|use) (it|that|this|am|them|(the|what) (other|new|offer|offered|replacement|they offer)\w*)\b|"
    r"^\W*(i )?accept\W*$|\bwere ya\b|\bmo gba\b|\bna yarda\b"
)
_TAKE = re.compile(r"\b(take|accept|want|choose|pick|give|bring|have|use|prefer)\b")
_REFUSES = re.compile(
    r"\b(don'?t|do not|not|no|never)( \w+)? (want|take|accept|like|need|choose|pick|bring)\b"
)
_SMALL_WORDS = frozenset("the please abeg biko jowo okay yes oya then instead just now".split())
_SOLD_OUT = re.compile(
    r"\bsold ?out\b|\bdon finish\b|\bplease choose\b|\bwhat (should|can|do|must) i choose\W*$"
)
_WAIT = re.compile(rf"\b(i'?ll|i will|we'?ll|i go|make i|let me|keep) (keep )?wait(ing)?\b|{_NOT_CANCEL}")
_FOR_THE_RIDER = re.compile(
    r"\bdelivery instructions?\b|\binstructions? (for|to) (the|my) (rider|driver)\b|\btell (the |my )?(rider|driver)\b"
)
_RECEIPT = re.compile(r"\b(receipt|invoice)s?\b")
_WHERE = re.compile(
    r"\bwhere( is|'?s)? ((my|our)|the (order|food|package|parcel|delivery|things|groceries))\b"
)
_TRACK = re.compile(
    rf"{_WHERE.pattern}|\b(track|tracking|status|rider|eta|don reach|dey come|(my|our) order)\b"
)
# "When will it arrive?", "why is my food late?", "abeg when e go reach?"
_WHEN = re.compile(
    r"^((please|abeg|biko|ok(ay)?|so|and|but|hi|hello)[, ]+)*(when|why|how long|is)\b.*"
    r"\b(it|e|(my|our) (food|delivery|groceries|things|stuff))\b.*\b(arrive|reach|come|coming|late|ready|taking)\b"
)
_PARCEL = re.compile(
    r"\b(package|parcel|courier|dispatch rider|waybill|send (a|my|this|some|am)\b|deliver (a|my|this) "
    r"(package|item|parcel|box)|i (dey )?sell online)"
)
_SUPPORT = re.compile(
    r"\b(human|agent|customer care|support|complain|complaint|problem|issue|wahala|refund|(money|cash|payment) back|collect my (money|cash|payment)|"
    r"(not|isn'?t|doesn'?t|no dey|never) work(ing)?|wrong address|talk to (someone|a "
    r"person)|help me with my order)\b"
)
# Money on its way back ("when will I get my refund?"), not a refund that they ask for ("I want my money back").
_MONEY_BACK = r"(refund(ed)?|money back)"
_MY_REFUND = re.compile(
    rf"^(?!.*\b(want?|need|request|give me|ask for|can i (get|have))( to)?( \w+)? (a |my )?{_MONEY_BACK}\b)"
    rf".*(\bmy refund\b|\brefund status\b|\b(where|when|status|how far|how long|yet|received?|see)\b.*\b{_MONEY_BACK}\b|"
    rf"\b{_MONEY_BACK}\b.*\b(yet|where|when|never|not|reach|enter|land)\b|"
    r"\b(where|when|has|did|never)\b.*\bmoney\b.*\bback\b|\bmoney\b.*\b(never|not|no)\b.*\bback\b|"
    r"\b(have|has|did|don)( \w+)? refund(ed)? (me|my)\b)",
    re.S,
)
# Where the account for a refund goes, and a number that the guard took out of the message (guardrails.py).
_BANK_ACCOUNT = r"\b(account (number|details)|bank (account|details))\b"
_BANK_DETAILS = re.compile(
    rf"\bbank details removed\b|{_BANK_ACCOUNT}.*\brefund|\brefund.*{_BANK_ACCOUNT}", re.S
)
_UNHAPPY = re.compile(r"\b(refund|(money|cash|payment) back|complain\w*|problem|issue|wahala)\b")
# A request to our team: one that they sent, or something that went wrong and could become one.
_MY_REQUEST = re.compile(MY_REQUEST)
_REQUEST_NUMBER = re.compile(r"\bhelp-([a-z0-9]{6})\b|\bhelp (?=[a-z]*\d)([a-z0-9]{6})\b")
_PROBLEMS = [(category, re.compile(rx, re.S)) for category, rx in PROBLEMS]
_THEIRS = r"(order|food|package|parcel|things|items|delivery|groceries|stuff)"
_NEVER_CAME = re.compile(
    rf"\b({_THEIRS}|it|e)( \w+)? (never|not|didn'?t|did not|no|hasn'?t|has not) (yet )?(came|come|arrived?|reach(ed)?|"
    rf"show(n|ed)? up)\b|\b(never|didn'?t|did not|haven'?t|have not|no) (yet )?(receive|received|get|got|gotten|see|seen|"
    rf"collect|collected) (my|our|the|any) (\w+ )?{_THEIRS}\b|\bnothing (came|arrived|reached)\b|"
    rf"\b{_THEIRS} (was|has been|got|don) (stolen|steal)\b|\b(someone|somebody|they) (stole|don steal) (my|our|the) {_THEIRS}\b"
)
_OPEN = re.compile(
    r"\b(open|go to|take me to|show me)\s+(the\s+|my\s+)?(food|groceries|grocery|pharmacy|market|beauty|packages?|"
    r"parcel|orders?|support|profile|"
    r"discover|home|rewards|plus)\b"
)
_HOW_TO_PAY = re.compile(HOW_TO_PAY)
_HAS_PAID = re.compile(HAS_PAID)
_TWICE = re.compile(
    r"\b(charged?|debit(ed)?|deduct(ed)?|paid|pay)( (me|us|my \w+))? (twice|two times)\b|"
    r"\bdouble[- ](charged?|debit(ed)?|payment|deduction)\b"
)
_TEAM_ASKS = [(tool, re.compile(rx, re.S)) for tool, rx in TEAM_ASKS]
# An order's code: without a digit in it only in capitals or behind a "#", since "number" and "status" could be one too.
_ORDER_CODE = re.compile(
    r"(?<![\w-])(?:#?([2-9A-HJKMNP-Z]{6})|#?((?=[a-z]*\d)[2-9a-hjkmnp-z]{6})|#([2-9a-hjkmnp-z]{6}))(?![\w-])"
)
# Where somebody names one of their own orders by it: behind such a word, or as the whole message.
_NAMED_ORDER = re.compile(
    r"(?:^\W*(?=\w+\W*$)|#|\b(order|package|parcel|waybill|cancel|track|is|about|of)(?: (?:number|code|no))?\W{1,3})"
    r"([2-9a-hjkmnp-z]{6})(?![\w-])",
    re.I,
)
_THEN = r"(?: (?:now|lately|today|this|in|over|during|for the|the last|last)\b.*)?\W*$"
_WHICH_SHOP = re.compile(
    rf"\bhow (?:is|are) (.+?) (?:doing|performing)\b|\bhow reliable is (.+?){_THEN}|"
    rf"\b(?:record|reliability|score) (?:of|for) (?:the )?(.+?){_THEN}"
)
_LAST_DAYS = re.compile(r"\b(\d{1,2}) days\b|\b(week)\b")
# Somebody who sends packages to buyers: how those buyers pay is another question than how an order is paid.
_SELLER = re.compile(
    r"\b(my|the) (buyer|customer|client|receiver|recipient)s?\b|\b(vendor|seller)s?\b|\bi (dey )?sell\b|"
    r"\b(rider|driver|you|una)( \w+){0,2} collect my (cash|money|payment)\b(?! back)|\b(cash|money|payment) for me\b"
)
_PLUS = re.compile(
    r"\b(yummy ?chops? plus|plus member(ship)?|membership|subscription|subscribe|free delivery)\b"
)
_REWARDS = re.compile(
    r"\b(yummy points|my points|points|rewards?|referr?al( code)?|refer|invite (a |my )?friends?|my vouchers?|"
    r"my coupons?)\b"
)
_GROUP = re.compile(
    r"\b(group orders?|order (with|for) (my )?(friends|colleagues|team|office)|split (the |our )?bill|"
    r"order together|(add|invite) (my |a |some )?friends? to (my |our |the |this )?order)\b"
)
_SHARES = re.compile(SHARES, re.S)
# Food or shopping for another time. "Where is my scheduled order?" and "cancel it" are about an order that there is.
_DAY = r"(tomorrow|tomoro|tmrw|next week|(mon|tues|wednes|thurs|fri|satur|sun)day)"
_TO_GET = r"((?<!my )order|buy|deliver|bring|send|want|wan|need|have|get|eat|plan|food|meals?|lunch|dinner|breakfast|groceries)"
_AGREES = r"(yes|yeah|ok(ay)?|oya|sure|please|abeg|but|make|it|e|be|for|on|the|plan|option|one|first|second|third|\d)"
_LATER = re.compile(
    r"^(?!.*\b(where|when|why|status|track(ing)?|cancel\w*)\b).*"
    r"(\bschedul(e|ed|ing)\b|\bpre-?order\b|\b(order|deliver|bring|for|in)( \w+){0,2} (later|advance)\b|"
    rf"\b{_TO_GET}\b.*\b{_DAY}\b|\b{_DAY}\b.*\b{_TO_GET}\b|^\W*({_AGREES}\W+)*{_DAY}\W*$)",
    re.S,
)
# "Deliver it at 7pm" is for another time as well. "By 7pm" is not: that is how long a plan may take.
_AT_A_TIME = re.compile(
    r"^(?!.*\b(where|when|why|status|my (order|food))\b).*\b(order|deliver|bring|send|want|need)\b.*"
    r"\b(at|around) \d{1,2}([:.]\d\d)? ?(am|pm)\b",
    re.S,
)
# What they change themselves in their profile.
_MY_PROFILE = re.compile(
    r"\b(delete|close) my account\b|"
    r"\b(change|update|edit|correct) my (phone|number|e-?mail|name|address|profile|allerg\w+)\b"
)
# Questions that a help article answers, with the words that find it (`search_help_articles` gives the best one first).
_HELP_ON = (
    (
        "delivery confirmation code",
        re.compile(
            r"\b(delivery|confirmation|4[- ]digit) (code|pin)\b|\b(rider|driver)\b.*\b(code|pin)\b|"
            r"\b(code|pin)\b.*\b(rider|driver)\b",
            re.S,
        ),
    ),
    (
        "how delivery and service fees work",
        re.compile(
            r"\b(delivery|service|small[- ]order) (fees?|charges?)\b|\bfees\b|\bhow much (is|be|for) (the |una )?delivery\b"
        ),
    ),
    (
        "refunds and missing items",
        re.compile(r"\bhow (do|does|are)\b.*\brefunds?\b|\brefund (policy|rules?)\b", re.S),
    ),
)
_TRACKING_CODE = re.compile(r"\b(?:ycw|gmw)[2-9a-hj-np-z]{8}\b")
_WAYBILL = re.compile(
    r"\b(waybill|interstate|another state|other states?|another city|outside (lagos|enugu))\b"
)
_WAYBILL_CITY = re.compile(r"\b(?:to|for|go)\s+(lagos|enugu|abuja|port harcourt|portharcourt|ph)\b")
_MY_WAYBILL = re.compile(r"\b(where is|track|status of|wetin happen to) (my )?(waybill|interstate)")
_GREET = re.compile(
    r"^(hi|hello|hey|good (morning|afternoon|evening)|how far|ndewo|kedu|bawo|e kaaro|ekaaro|sannu|ina kwana|"
    r"hiya|howdy)\b"
)
_HELP = re.compile(r"^(help|what can you do|who are you|menu)\b")
_NEAR = re.compile(
    r"\b(near ?by|near me|near here|close to me|close by|closest|nearest|around me|around here|in my area|"
    r"for my area|dey near|wey near|"
    r"(which|what|any) (\w+ )?(restaurants?|shops?|stores?|supermarkets?|pharmac(y|ies)|places?) (is |are |dey )?open)\b"
)
_FAST = re.compile(r"\b(fastest|quickest|soonest|shortest wait)\b")
_PLACE = re.compile(
    r"\b(restaurants?|kitchens?|places?|spots?|shops?|stores?|bukka|buka|joints?|vendors?|food|chop|deliver\w*)\b"
)
_MINE = re.compile(r"\b(my order|my rider|my food|my package|where is my|where my)\b")
_WITHIN = re.compile(r"\b(?:in|under|within|less than|below)\s+(\d{2,3})\s*(?:min|mins|minutes)\b")
_STARS = re.compile(r"\b([1-5](?:\.\d)?)\s*\+?\s*stars?\b")
_CHEAP = re.compile(r"\b(cheap|cheaper|budget|affordable|not expensive|low ?cost)\b")
_SORTS = (
    ("fastest", re.compile(r"\b(fastest|quickest|soonest|shortest wait)\b")),
    ("best_rated", re.compile(r"\b(best|top|highest|highly)[ -]rated\b|\bbest\b")),
    ("cheapest_delivery", re.compile(r"\b(cheapest|free|lowest|low) delivery\b")),
)
_SORT_LABEL = {
    "fastest": "quickest first",
    "closest": "closest first",
    "best_rated": "best rated first",
    "cheapest_delivery": "cheapest delivery first",
}


def nearby_args(text: str) -> dict[str, Any] | None:
    """find_nearby_restaurants arguments for a 'near me' / 'fastest' question, or None if it isn't one."""
    p = plain(text)
    if (
        _MINE.search(p)
        or _PARCEL.search(p)
        or not (_NEAR.search(p) or (_FAST.search(p) and _PLACE.search(p)))
    ):
        return None
    if parse_budget(text):  # an amount means a meal plan within that budget
        return None
    args: dict[str, Any] = {"service": _nearby_service(p)}
    args["sort_by"] = next((sort for sort, rx in _SORTS if rx.search(p)), "closest")
    within = _WITHIN.search(p)
    if within:
        args["max_minutes"] = max(10, min(180, int(within.group(1))))
    stars = _STARS.search(p)
    if stars:
        args["min_rating"] = float(stars.group(1))
    if _CHEAP.search(p):
        args["max_price_level"] = 2
    food = _keyword(text, _FOOD)
    if food and food not in _GENERIC_FOOD and args["service"] == "food":
        args["query"] = food
    return args


_BEAUTY = re.compile(
    r"\b(serum|sunscreen|spf|moisturi[sz]er|cream|lotion|shea|black soap|soap|lipstick|foundation|powder|perfume|"
    r"fragrance|body mist|edge control|conditioner|shampoo|beard|toner|skincare|skin care|make ?up|cosmetics|"
    r"body butter|body oil|hair oil|scalp|curl|bonnet|chebe|castor oil)\b"
)
# Shop products (ADR-0018). Only words that are clearly a product: "rice" or "yam" alone still means a meal.
_PHARMACY = re.compile(
    r"\b(paracetamol|panadol|ibuprofen|vitamin c|multivitamins?|vitamins?|cough syrup|antacid|plasters?|bandages?|"
    r"antiseptic|thermometer|condoms?|sanitary pads?|lozenges?|nasal spray|eye drops|rehydration salts?|"
    r"first aid|mosquito repellent|pharmacy|pharmacies|chemist|medicines?|drugs|headache|malaria|fever)\b"
)
_GROCERY = re.compile(
    r"\b(bottled water|pack of water|milk|bread|eggs?|sugar|indomie|corn ?flakes|cereal|toilet (paper|rolls?)|"
    r"tissue|detergent|bleach|diapers?|baby wipes|toothpaste|soft drinks?|malt|juice|butter|margarine|mayonnaise|"
    r"ketchup|vegetable oil|groundnut oil|semovita|seasoning cubes?|tin(ned)? tomato(es)?|sardines?|corned beef|"
    r"biscuits?|groceries|grocery|supermarkets?)\b"
)
_MARKET = re.compile(
    r"\b(derica|garri|tatashe|rodo|fresh tomato(es)?|fresh pepper|ugwu|ugu|waterleaf|bitter ?leaf|crayfish|"
    r"stockfish|okporoko|iru|palm oil|raw (beef|chicken|goat meat|meat|fish)|tubers? of yam|soup combo|"
    r"foodstuffs?|market shopping|market)\b"
)
# Words that name a whole service, not a product: open the service instead of searching for the word. What helps with a
# headache is for them to choose there.
_GENERIC_SHOP = {
    "pharmacy": "pharmacy",
    "pharmacies": "pharmacy",
    "chemist": "pharmacy",
    "medicine": "pharmacy",
    "medicines": "pharmacy",
    "first aid": "pharmacy",
    "drugs": "pharmacy",
    "headache": "pharmacy",
    "malaria": "pharmacy",
    "fever": "pharmacy",
    "groceries": "grocery",
    "grocery": "grocery",
    "supermarket": "grocery",
    "supermarkets": "grocery",
    "foodstuff": "market",
    "foodstuffs": "market",
    "market shopping": "market",
    "market": "market",
}
_SHOPS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pharmacy", _PHARMACY),
    ("grocery", _GROCERY),
    ("market", _MARKET),
)


def _nearby_service(p: str) -> str:
    """Which kind of place a 'near me' question is about."""
    for service, rx in _SHOPS:
        if rx.search(p):
            return service
    return "beauty" if _BEAUTY.search(p) else "food"


_FOOD = re.compile(
    r"\b(jollof|fried rice|ofada|rice|suya|shawarma|pizza|burger|chicken|amala|egusi|efo|soup|pepper ?soup|swallow|"
    r"pounded yam|fufu|eba|small chops|puff ?puff|moi ?moi|plantain|dodo|beans|yam|chapman|zobo|smoothie|abacha|"
    r"nkwobi|okpa|meat ?pie|pasta|spaghetti|wings|catfish|gizzard|kilishi|asun|isi ewu|onugbu|oha|ogbono|"
    r"afang|edikang ikong|bole|noodles|salad|food|meal|lunch|dinner|breakfast|chop|hungry|nri|ounje|abinci)\b"
)
_BUDGET = re.compile(
    r"(?:₦|\bngn|\bn(?=\s*[0-9])|\bnaira)\s*([0-9][0-9,.]*)\s*(k\b)?|\b([0-9][0-9,.]*)\s*(k|naira|thousand)\b"
)
_DEADLINE = re.compile(r"\b(?:before|by|latest)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b")
_NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}
_PARTY = re.compile(
    r"\bfor (\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\b(?:\s+(?:people|persons|of us|pple))?|"
    r"\b(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:people|persons)\b"
)
_ORDINAL = {"first": 1, "second": 2, "third": 3}
_SCREEN_WORDS = {
    "food": "food",
    "groceries": "grocery",
    "grocery": "grocery",
    "pharmacy": "pharmacy",
    "market": "market",
    "beauty": "beauty",
    "package": "parcel",
    "packages": "parcel",
    "parcel": "parcel",
    "order": "orders",
    "orders": "orders",
    "support": "support",
    "profile": "profile",
    "discover": "discover",
    "home": "home",
    "rewards": "rewards",
    "plus": "plus",
}


def parse_budget(text: str) -> int | None:
    m = _BUDGET.search(text.lower())
    if not m:
        return None
    raw, suffix = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
    try:
        value = float(raw.replace(",", ""))
    except ValueError:
        return None
    if suffix in ("k", "thousand"):
        value *= 1000
    return int(value) if 100 <= value <= 1_000_000 else None


def parse_party(text: str) -> int:
    m = _PARTY.search(plain(text))
    if not m:
        return 1
    token = m.group(1) or m.group(2)
    n = _NUMBER_WORDS.get(token) if not token.isdigit() else int(token)
    return max(1, min(10, n or 1))


def parse_deadline(text: str) -> str | None:
    m = _DEADLINE.search(plain(text))
    if not m:
        return None
    hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ampm == "pm" and hour < 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    elif ampm is None and 1 <= hour <= 9:
        hour += 12  # "before 8" at meal times means 8pm
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{hour:02d}:{minute:02d}"


def _keyword(text: str, rx: re.Pattern[str]) -> str | None:
    m = rx.search(plain(text))
    return m.group(0) if m else None


_DIET = re.compile(r"\b(vegetarian|veggie|vegan|halal|gluten[- ]free)\b")
_ALLERGEN = (
    r"(?:peanuts?|groundnuts?|nuts?|cashews?|almonds?|milk|dairy|lactose|cheese|butter|eggs?|fish|stockfish|okporoko|"
    r"shellfish|crayfish|shrimps?|prawns?|crabs?|seafood|wheat|gluten|soya?|soybeans?|sesame|beniseed)"
)
# "no", "without" and "I don't eat" go before a great many things ("no problem", "I don't eat much"): there only the foods
# above count. After "allergic to" the customer's own words do, up to the next part of the sentence.
_WITHOUT = re.compile(
    r"\b(?:no|without|avoid|(?:don'?t|do not|can'?t|cannot|no dey|no fit|never) (?:eat|chop|take))\s+(?:any\s+)?"
    rf"({_ALLERGEN}(?:(?:\s*,\s*|\s+(?:and|or)\s+)(?:no\s+)?{_ALLERGEN})*)\b"
    rf"|\b({_ALLERGEN})\s+(?:allerg\w+|intoleran\w+)\b"
)
_ALLERGIC_TO = re.compile(r"\ballerg\w+ to\s+([a-z, ]+)")
_SENTENCE_GOES_ON = re.compile(
    r"\b(i|we|my|me|it|so|but|please|abeg|biko|find|get|order|need|want|can|for|under|below|before|by|with|in|at|on|the)\b"
)


def food_needs(text: str) -> tuple[list[str], list[str]]:
    """The diets and the allergies named in a message, for the meal planner (which knows that groundnuts are peanuts)."""
    p = plain(text)
    diets = [d.replace("veggie", "vegetarian").replace("-", "_").replace(" ", "_") for d in _DIET.findall(p)]
    named = [a or b for a, b in _WITHOUT.findall(p)]
    named += [_SENTENCE_GOES_ON.split(m, maxsplit=1)[0] for m in _ALLERGIC_TO.findall(p)]
    words = [w.strip() for part in named for w in re.split(r",|\band\b|\bor\b|\bno\b", part)]
    return list(dict.fromkeys(diets)), list(dict.fromkeys(w[:40] for w in words if w))[:10]


_GENERIC_FOOD = frozenset(
    {"food", "meal", "lunch", "dinner", "breakfast", "chop", "hungry", "nri", "ounje", "abinci"}
)


# ------------------------------------------------------------------------------------------------ something is sold out
def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{3,}", plain(text))) - {"the", "and", "with"}


def _question_about(questions: list[dict[str, Any]], p: str) -> dict[str, Any]:
    """The question whose thing the message names, else the first one: that is the one Yummy asked."""
    said = _words(p)
    return max(questions, key=lambda q: len(said & _words(f"{q['sold_out']} {q.get('offered_instead', '')}")))


def chosen(question: dict[str, Any], p: str) -> str | None:
    """Which of its choices a message means, or None when it does not say so."""
    number = _CHOICE.match(p)
    if number:
        answers = [c["answer"] for c in question["choices"]]
        n = int(number.group(1)) if number.group(1) else _ORDINAL[number.group(2)]
        return answers[n - 1] if n <= len(answers) else None
    if _CANCEL.search(p):
        return "cancel_order"
    said, gone = _words(p), _words(question["sold_out"])
    offered = _words(question.get("offered_instead", ""))
    if _LEAVE_OUT.search(p) or (_LEAVE.search(p) and said & (gone - offered)):
        return "remove"
    if _REFUSES.search(p):
        return None
    named = said & (offered - gone or offered)  # of "Fried rice" for "Jollof rice", "rice" says nothing
    if _TAKE_IT.search(p) or (named and (_TAKE.search(p) or said <= offered | _SMALL_WORDS)):
        return "accept"
    return None


def question_text(question: dict[str, Any], lang: Lang) -> str:
    """What is sold out, what the customer can choose and what each choice gives back, the words to say, and until when."""
    lines = [say("choose", lang, text=question["text"])]
    if question.get("shop_says"):
        lines[0] += " " + say("shop_says", lang, note=question["shop_says"])
    if question.get("contains_or_may_contain"):
        lines.append(say("may_contain", lang, what=", ".join(question["contains_or_may_contain"])))
    for n, choice in enumerate(question["choices"], start=1):
        means = say("leave_out", lang) if choice["answer"] == "remove" else choice["means"]
        back = choice.get("money_back")
        lines.append(f"{n}. {means}" + (f" ({say('money_back', lang, amount=back)})" if back else ""))
    words = [f"'{ANSWER_WORDS[lang][c['answer']]}'" for c in question["choices"]]
    lines.append(say("choose_how", lang, words=" or ".join(words)))
    if question.get("answer_by"):
        can_stay = any(c["answer"] == "remove" for c in question["choices"])
        then = say("then_off" if can_stay else "then_cancelled", lang)
        lines.append(say("choose_by", lang, time=question["answer_by"], then=then))
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------ model
class OfflineModels:
    """ModelFactory implementation (see llm.py)."""

    model_name = "gudy-offline"
    deterministic_routing = True  # the graph uses keyword routing instead of asking a model

    def for_tools(self, tools: list[dict[str, Any]]) -> _OfflineAgent:
        return _OfflineAgent({t["function"]["name"] for t in tools})

    def for_structured(self, schema: type) -> _NoRouter:
        return _NoRouter()


class _NoRouter:
    async def ainvoke(self, messages: Any, config: Any = None, **_: Any) -> RouteDecision:
        raise RuntimeError("offline mode routes by keywords")


def _call(name: str, args: dict[str, Any]) -> AIMessage:
    return AIMessage(
        content="", tool_calls=[{"name": name, "args": args, "id": f"offline_{uuid.uuid4().hex[:12]}"}]
    )


def _payload(msg: ToolMessage) -> dict[str, Any]:
    try:
        body = json.loads(msg.content if isinstance(msg.content, str) else str(msg.content))
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


class _OfflineAgent:
    def __init__(self, tools: set[str]) -> None:
        self.tools = tools

    async def ainvoke(self, messages: list[AnyMessage], config: Any = None, **_: Any) -> AIMessage:
        system = next((m for m in messages if isinstance(m, SystemMessage)), None)
        human_idx = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1)
        text = str(messages[human_idx].content) if human_idx >= 0 else ""
        lang = detect_language(text)
        name = _first_name(system)
        turn_results = [m for m in messages[human_idx + 1 :] if isinstance(m, ToolMessage)]
        if turn_results:
            return self._after_tools(messages[:human_idx], turn_results, text, lang)
        return self._first_step(messages[:human_idx], text, lang, name)

    # -------------------------------------------------------------------------- deciding what to do
    def _can(self, tool: str) -> bool:
        return tool in self.tools

    def _first_step(self, history: list[AnyMessage], text: str, lang: Lang, name: str) -> AIMessage:
        p = plain(text).strip()

        for_our_team = self._for_our_team(p, text, lang)
        if for_our_team:
            return for_our_team
        code = named_order(text)
        which = {"order_id": code} if code else {}
        # An account number is never taken here: the refund that waits for one says where it goes.
        if _BANK_DETAILS.search(p) and self._can("get_order_status"):
            return _call("get_order_status", {**which, "about_refund": True})
        # First of all: "ok, can I pay cash?" and "plan 1, how do I pay?" are questions, not a yes to what is still open.
        if _HOW_TO_PAY.search(p):
            return self._about_paying(p, lang)

        # Yummy asked whether our team should get what they wrote.
        request = _request_to_send(history)
        if request and self._can("create_support_ticket"):
            if _YES.match(p):
                return _call("create_support_ticket", request)
            if _NO.match(p):
                return AIMessage(content=ACK[lang] + say("declined", lang))

        # Something of the order that was last spoken of is sold out: "leave it out", "cancel the order", "1" and "yes"
        # answer that, before they can mean anything else.
        asked = _order_with_a_question(history)
        answer = self._answer_sold_out(asked, p, lang)
        if answer:
            return answer

        # Follow-ups to the latest thing Yummy offered that is still open (a plan, a draft or a parcel quote).
        offer, prev = _latest_offer(history)
        data = prev.get("data") or {}
        # What Yummy orders is made right away, so "order it tomorrow" is no yes to it.
        later = _LATER.search(p) or (_AT_A_TIME.search(p) and not parse_budget(text))
        later = later and not _PARCEL.search(p) and self._can("create_order_draft")
        if later and offer and offer != "get_parcel_quote":
            return AIMessage(content=ACK[lang] + say("later", lang))
        pick = _PLAN_PICK.search(p)
        if pick:
            plans_tool, plans = _latest(history, {"plan_meal_within_budget"})
            if plans_tool and (plans.get("data") or {}).get("plans") and self._can("create_order_draft"):
                n = int(pick.group(1)) if pick.group(1) else _ORDINAL.get(pick.group(2) or "", 1)
                return _call("create_order_draft", {"plan_ref": f"plan-{n}"})
        # "Cancel it" is about the order that it names, or that was last spoken of. After a plan or a draft it only means "no".
        told, order = _latest(history, _OFFERS | _ORDER_NEWS)
        spoken_of = (order.get("data") or {}).get("order_id") if told in _ORDER_NEWS else None
        if spoken_of and _another_kind(order["data"], p):
            spoken_of = None
        if _CANCEL.search(p) and (which or spoken_of or not offer or _CANCEL_ORDER.search(p)):
            if self._can("get_order_status"):
                return _call("get_order_status", which or ({"order_id": spoken_of} if spoken_of else {}))
        if (order.get("data") or {}).get("waiting") and _WAIT.search(p):
            return AIMessage(content=ACK[lang] + say("keep_waiting", lang))
        if offer and _NO.match(p):  # first: "don't order it" and "no, order it later" name the order too
            return AIMessage(
                content=ACK[lang] + say("not_paid" if offer == "create_order_draft" else "declined", lang)
            )
        if offer and (_YES.match(p) or _ORDER_NOW.search(p)):
            if offer == "plan_meal_within_budget" and data.get("plans") and self._can("create_order_draft"):
                return _call("create_order_draft", {"plan_ref": data["plans"][0]["plan_ref"]})
            if offer == "create_order_draft" and data.get("order_id") and self._can("confirm_order"):
                return _call("confirm_order", {"order_id": data["order_id"]})
            if offer == "get_parcel_quote" and data.get("quote_id") and self._can("book_parcel"):
                return _call("book_parcel", {"quote_id": data["quote_id"]})

        # New requests.
        # Somebody who was told by a notice that they have to choose: what is open is read, and then answered.
        nothing_shown = not any(isinstance(m, ToolMessage) for m in history)
        takes_it = nothing_shown and not later and _TAKE_IT.search(p)
        if _SOLD_OUT.search(p) or _LEAVE_OUT.search(p) or takes_it:
            if self._can("answer_sold_out_question"):
                return _call("get_order_status", which)
        number = _REQUEST_NUMBER.search(p)
        if (number or _MY_REQUEST.search(p)) and self._can("get_my_requests"):
            found = number and (number.group(1) or number.group(2)).upper()
            return _call("get_my_requests", {"reference": f"HELP-{found}"} if found else {})
        if _MY_REFUND.search(p) and self._can("get_order_status"):
            return _call("get_order_status", {**which, "about_refund": True})
        # Something went wrong with what they ordered: which order it is about, and then whether our team should get it.
        if _NEVER_CAME.search(p) and self._can("get_order_status"):
            return _call("get_order_status", which)
        if problem(p) and self._can("create_support_ticket"):
            return _call("list_my_orders", {"limit": 20})
        if later:
            return AIMessage(content=ACK[lang] + say("later", lang))
        if _GREET.match(p) or _HELP.match(p):
            intro = GREETING[lang].format(name=f" {name}" if name else "")
            note = ENGLISH_NOTE if lang in ("ig", "yo", "ha") else ""
            return AIMessage(content=f"{intro} {say('intro', lang)}{note}")
        if self._can("search_restaurants"):
            if _FAVOURITES.search(p):
                return _call("search_restaurants", {"only_favourites": True})
            shop = _IS_IT_OPEN.match(p)
            if shop and shop["shop"] not in _NO_SHOP | _GENERIC_SHOP.keys():
                named = {"query": shop["shop"], "service": "all", "open_now": False, "limit": 3}
                return _call("search_restaurants", named)
        if _AGAIN.search(p) and self._can("reorder"):
            return _call("list_my_orders", {"limit": 20})
        nearby = nearby_args(text)
        if nearby and self._can("find_nearby_restaurants"):
            return _call("find_nearby_restaurants", nearby)
        screen = _OPEN.search(p)
        if screen and self._can("open_screen"):
            return _call("open_screen", {"screen": _SCREEN_WORDS[screen.group(3)]})
        waybill = _TRACKING_CODE.search(p)
        if waybill and self._can("track_waybill"):
            return _call("track_waybill", {"tracking_code": waybill.group(0).upper()})
        if _MY_WAYBILL.search(p) and self._can("track_waybill"):
            return _call("track_waybill", {})
        city = _WAYBILL_CITY.search(p)
        if (_WAYBILL.search(p) or (city and _PARCEL.search(p))) and self._can("get_waybill_options"):
            return _call("get_waybill_options", {"destination": city.group(1)} if city else {})
        if (
            city
            and city.group(1) in ("abuja", "port harcourt", "portharcourt", "ph")
            and self._can("get_waybill_options")
        ):
            return _call("get_waybill_options", {"destination": city.group(1)})
        if (_GROUP.search(p) or _SHARES.search(p)) and self._can("get_group_orders"):
            return _call("get_group_orders", {})
        if _PLUS.search(p) and self._can("get_plus_membership"):
            return _call("get_plus_membership", {})
        if _REWARDS.search(p) and self._can("get_rewards"):
            return _call("get_rewards", {})
        if _TOTALS.search(p) and self._can("get_order_totals"):
            return _call("get_order_totals", {})
        for query, asks in _HELP_ON:
            if asks.search(p) and self._can("search_help_articles"):
                return _call("search_help_articles", {"query": query})
        if _SERVICES.search(p) and self._can("list_services"):
            return _call("list_services", {})
        budget = parse_budget(text)
        if budget and not _BEAUTY.search(p) and self._can("plan_meal_within_budget"):
            args: dict[str, Any] = {"budget_naira": budget, "party_size": parse_party(text)}
            deadline = parse_deadline(text)
            if deadline:
                args["deliver_before"] = deadline
            diets, allergies = food_needs(text)
            if diets:
                args["dietary"] = diets
            if allergies:
                args["exclude_allergens"] = allergies
            return _call("plan_meal_within_budget", args)
        on_its_page = _RECEIPT.search(p) or (_FOR_THE_RIDER.search(p) and not _PARCEL.search(p))
        if on_its_page and self._can("open_screen"):
            page = {"screen": "order", "order_id": spoken_of} if spoken_of else {"screen": "orders"}
            return _call("open_screen", page)
        has_paid = (_HAS_PAID.search(p) or _TWICE.search(p)) and self._can("get_payment_status")
        for_it = re.search(r"\bpaid for (my|the|a) (package|parcel|waybill|delivery)\b", p)
        if has_paid and (which or for_it or not _PARCEL.search(p)):
            return _call("get_order_status", {**which, "says_paid": True})
        if _PARCEL.search(p) and not _WHERE.search(p) and self._can("open_screen"):
            return _call("open_screen", {"screen": "parcel"})
        if _TRACK.search(p):
            if self._can("get_delivery_tracking") and re.search(r"\b(rider|track|tracking|eta|where)\b", p):
                return _call("get_delivery_tracking", which)
            if self._can("get_order_status"):
                return _call("get_order_status", which)
        if _SUPPORT.search(p) and self._can("get_support_contacts"):
            return _call("get_support_contacts", {})
        if (_WHEN.search(p) or (which and len(p.split()) <= 6)) and self._can("get_order_status"):
            return _call("get_order_status", which)
        # "I'm allergic to eggs" does not ask for eggs. Only a meal plan can leave something out here.
        if (_ALLERGIC_TO.search(p) or _MY_PROFILE.search(p)) and self._can("open_screen"):
            return _call("open_screen", {"screen": "profile"})
        beauty = _keyword(text, _BEAUTY)
        if beauty and self._can("search_food_items"):
            return _call("search_food_items", {"query": beauty, "service": "beauty"})
        for service, rx in _SHOPS:
            word = _keyword(text, rx)
            if not word:
                continue
            if word in _GENERIC_SHOP:
                if self._can("open_screen"):
                    return _call("open_screen", {"screen": _GENERIC_SHOP[word]})
            elif self._can("search_food_items"):
                return _call("search_food_items", {"query": word, "service": service})
        food = _keyword(text, _FOOD)
        if food and food not in _GENERIC_FOOD and self._can("search_food_items"):
            return _call("search_food_items", {"query": food, "service": "food"})
        if food and self._can("open_screen"):
            return _call("open_screen", {"screen": "food"})
        return AIMessage(content=self._not_understood(lang))

    def _not_understood(self, lang: Lang) -> str:
        """What else can be asked. A kitchen and our own people are not told to look for food."""
        if self._can("list_restaurant_orders") or self._can("get_restaurant_analytics"):
            return say("unknown_shop", lang)
        if self._can("get_admin_overview") or self._can("get_admin_analytics"):
            may_ask = [about for tool, about in _TEAM_MAY_ASK.items() if self._can(tool)]
            return (
                say("unknown_team", lang, what=", ".join(may_ask))
                if may_ask
                else say("unknown_figures", lang)
            )
        return say("unknown", lang)

    def _for_our_team(self, p: str, text: str, lang: Lang) -> AIMessage | None:
        """What our own people ask, each as far as their role goes. Nobody else is given these tools, and what they ask as a
        customer is about "my" order, refund or request."""
        number = _REQUEST_NUMBER.search(p)
        if number and self._can("list_open_tickets") and not re.search(r"\bmy\b", p):
            found = (number.group(1) or number.group(2)).upper()
            return _call("list_open_tickets", {"number": f"HELP-{found}"})
        not_yours = False
        for tool, asks in _TEAM_ASKS:
            if not asks.search(p):
                continue
            if not self._can(tool):
                not_yours = self._can("get_admin_overview")  # everybody of our team has that one
                continue
            args: dict[str, Any] = {}
            if tool == "get_customer_figures":
                code = _ORDER_CODE.search(text)
                if not code:
                    continue
                args = {"order_code": next(c for c in code.groups() if c).upper()}
            if tool == "get_shop_record":
                shop, days = _WHICH_SHOP.search(p), _LAST_DAYS.search(p)
                if not shop:
                    continue
                args = {"shop": next(s for s in shop.groups() if s)[:80]}
                if days:
                    args["days"] = min(max(int(days.group(1) or 7), 1), 90)
            return _call(tool, args)
        return AIMessage(content=say("team_not_yours", lang)) if not_yours else None

    def _answer_sold_out(
        self, order: dict[str, Any], p: str, lang: Lang, *, just_read: bool = False
    ) -> AIMessage | None:
        """What the customer wants when something of this order is sold out, or None when they speak of something else.
        Nothing is chosen for them: what they chose is shown for approval, and an answer that is none gets the choices again.
        `just_read`: they have not seen the choices yet, so only a message that names one counts."""
        questions = order.get("please_choose") or []
        if not questions or not self._can("answer_sold_out_question"):
            return None
        question = _question_about(questions, p)
        answers = [c["answer"] for c in question["choices"]]
        wanted, short = chosen(question, p), len(p.split()) <= 5
        if wanted is None and not just_read and short and _YES.match(p) and "accept" in answers:
            wanted = "accept"
        if wanted in answers:
            args = {"order_id": order["order_id"], "change_id": question["change_id"], "answer": wanted}
            return _call("answer_sold_out_question", args)
        if just_read:
            return None
        about_it = _words(p) & _words(f"{question['sold_out']} {question.get('offered_instead', '')}")
        if wanted or about_it or _CHOICE.match(p) or (short and (_YES.match(p) or _NO.match(p))):
            return AIMessage(content=ACK[lang] + question_text(question, lang))
        return None

    def _about_paying(self, p: str, lang: Lang) -> AIMessage:
        """One answer for everybody who asks how to pay. A seller asks about the buyer's money, somebody who has paid
        about the order, and a share of a group order, Plus, rewards and refunds have an answer of their own."""
        if _SELLER.search(p):
            if self._can("open_screen"):
                return _call("open_screen", {"screen": "parcel"})
            return AIMessage(content=ACK[lang] + say("buyer_pays", lang))
        if _SHARES.search(p) and self._can("get_group_orders"):
            return _call("get_group_orders", {})
        if _PLUS.search(p) and self._can("get_plus_membership"):
            return _call("get_plus_membership", {})
        if _REWARDS.search(p) and self._can("get_rewards"):
            return _call("get_rewards", {})
        if "refund" in p or re.search(r"\b(money|payment) back\b", p):
            return AIMessage(content=ACK[lang] + say("refund", lang))
        if _HAS_PAID.search(p) and self._can("get_order_status"):
            code = named_order(p)
            return _call("get_order_status", {**({"order_id": code} if code else {}), "says_paid": True})
        return AIMessage(content=ACK[lang] + say("pay", lang))

    # -------------------------------------------------------------------------- after tools ran
    def _after_tools(
        self, history: list[AnyMessage], results: list[ToolMessage], text: str, lang: Lang
    ) -> AIMessage:
        last = results[-1]
        tool = last.name or ""
        body = _payload(last)
        p = plain(text)
        if "error" in body:
            message = (body["error"] or {}).get("message", "something went wrong")
            if message.split(" ")[0].lower() in _STARTS:
                message = message[0].lower() + message[1:]
            return AIMessage(content=SORRY[lang] + message)
        if body.get("declined"):
            said = ACK[lang] + say("not_paid" if tool == "confirm_order" else "declined", lang)
            asked = _order_with_a_question([*history, *results]).get("please_choose")
            if tool == "answer_sold_out_question" and asked:
                said += f" {say('still_open', lang)}\n{question_text(_question_about(asked, p), lang)}"
            return AIMessage(content=said)
        data = body.get("data") or {}

        # Chain the vision flow in one turn: "… for two, order it" → plan → draft → approval screen.
        if tool == "plan_meal_within_budget" and data.get("plans") and _ORDER_NOW.search(p):
            if self._can("create_order_draft"):
                return _call("create_order_draft", {"plan_ref": data["plans"][0]["plan_ref"]})
        if tool == "create_order_draft" and data.get("order_id") and self._can("confirm_order"):
            if _ORDER_NOW.search(p) or _PLAN_PICK.search(p) or _YES.match(p.strip()):
                return _call("confirm_order", {"order_id": data["order_id"]})
        # "Cancel my package" while a newer order is on its way as well: theirs is read, and the other one is left alone.
        kind = _another_kind(data, p) if tool in ("get_order_status", "get_delivery_tracking") else None
        if kind:
            others = data.get("others_going_on") or []
            other = next((o for o in others if o["what"].startswith(kind)), None)
            if other:
                return _call(tool, {"order_id": other["order_id"]})
            if kind == "waybill" and self._can("track_waybill"):
                return _call("track_waybill", {})
        # "Leave it out" or "cancel my order" about an order with a question that Yummy had not told them of yet.
        if tool in ("get_order_status", "get_delivery_tracking"):
            answer = self._answer_sold_out(data, p, lang, just_read=True)
            if answer:
                return answer
        # "Cancel my order": the approval screen while that is possible, else why it isn't.
        if tool == "get_order_status" and data.get("order_id") and _CANCEL.search(p):
            if data.get("can_cancel"):
                if self._can("cancel_order"):
                    return _call("cancel_order", {"order_id": data["order_id"]})
            elif not data.get("called_off"):
                why = data.get("cancel_note") or say("no_cancel", lang)
                return AIMessage(content=f"{ACK[lang]}{render(tool, data, lang, p)} {why}")

        # What went wrong: the order it is about, with the button to its page, and the question whether our team should get it.
        if tool == "list_my_orders" and _AGAIN.search(p) and not problem(p):
            before = _order_it_is_about(data, p, from_a_shop=True)
            if before is None:
                return AIMessage(content=ACK[lang] + say("no_orders", lang))
            return _call("reorder", {"order_id": before["order_id"]})
        if tool == "list_my_orders" and problem(p):
            about = _order_it_is_about(data, p)
            if about is None:
                return _call("get_support_contacts", {})
            return _call("open_screen", {"screen": "order", "order_id": about["order_id"]})
        if tool == "open_screen" and len(results) > 1 and results[-2].name == "list_my_orders":
            about = _order_it_is_about(_payload(results[-2]).get("data") or {}, p) or {}
            words = text if len(text) <= 200 else f"{text[:199]}…"
            told = {"what": _what_it_is(about), "placed": about.get("placed")}
            return AIMessage(content=ACK[lang] + say("to_our_team", lang, words=words, **told))
        if tool == "get_order_status" and data.get("can_report_not_received") and _NEVER_CAME.search(p):
            return _call("open_screen", {"screen": "order", "order_id": data["order_id"]})
        if tool == "get_order_status" and not (data.get("order_id") or data.get("group_orders")):
            # What a friend ordered for them, for one, or a payment that was for something else.
            wrong = _NEVER_CAME.search(p) or _HAS_PAID.search(p) or _TWICE.search(p)
            if wrong and self._can("get_support_contacts"):
                return _call("get_support_contacts", {})
        if tool == "open_screen" and len(results) > 1 and _NEVER_CAME.search(p):
            told = render(results[-2].name or "", _payload(results[-2]).get("data") or {}, lang, p)
            return AIMessage(content=f"{ACK[lang]}{told} {say('never_came', lang)}")

        # The bank needs their account for a refund: what the API says about it, and the button to the page where it goes.
        if tool in _REFUND_NEWS and self._can("open_screen"):
            if any(r.get("bank_details_missing") for r in data.get("refunds") or []):
                return _call("open_screen", {"screen": "order", "order_id": data["order_id"]})
        if tool == "open_screen" and len(results) > 1 and results[-2].name in _REFUND_NEWS:
            told = render(results[-2].name, _payload(results[-2]).get("data") or {}, lang, p)
            return AIMessage(content=f"{ACK[lang]}{told} {say('bank_details_now', lang)}")

        # Somebody who says they paid: ask the provider about the order that still waits for its payment. Of two payments for
        # an order the second goes back, and that is told as a refund; with only one on our books it is for our team.
        twice = _TWICE.search(p)
        if tool == "get_order_status" and data.get("order_id") and self._can("get_payment_status"):
            if twice or (data.get("status") == "pending_payment" and _HAS_PAID.search(p)):
                return _call("get_payment_status", {"order_id": data["order_id"]})
        if tool == "get_payment_status" and twice and data.get("status") == "succeeded":
            if not data.get("refunds") and self._can("get_support_contacts"):
                return _call("get_support_contacts", {})
        if tool == "get_support_contacts" and twice and len(results) > 2:
            order, paid = (_payload(r).get("data") or {} for r in results[-3:-1])
            once = say("paid_once", lang, what=_what_it_is(order))
            told = [render("get_payment_status", paid, lang, p), once, render(tool, data, lang, p)]
            return AIMessage(content=ACK[lang] + " ".join(told))

        return AIMessage(content="\n".join([ACK[lang] + render(tool, data, lang, p), *_also(data, lang)]))


# How the texts of errors begin that go on behind "Sorry, ". Anything else ("HealthPlus is not taking orders") is a name.
_STARTS = frozenset(
    "a add an ask choose choice delivery everyone give it menu missing no none not nothing only option order our pickup "
    "please preparation provide quote refund refunds restaurant scheduled search something that the there these this too "
    "unknown we which you your".split()
)
_COMING_SOON = {"interstate": "interstate waybills", "pharmacy": "pharmacies"}


def render(tool: str, data: dict[str, Any], lang: Lang, text: str = "") -> str:
    """Turn a tool result into a short reply. Numbers are copied verbatim from the tool output."""
    if data.get("coming_soon"):  # they asked for a medicine or a pharmacy
        return say("pharmacy_soon", lang)
    if tool == "list_services":
        lines = [say("services", lang)]
        soon: list[str] = []
        for s in data.get("services", []):
            later = s.get("coming_soon") or []
            soon += later
            if s["service"] not in later:
                lines.append(f"• {s['name']}: {s['what_it_is']}")
        if soon:
            pretty = ", ".join(_COMING_SOON.get(x, x.replace("_", " ")) for x in soon)
            lines.append(say("coming_soon", lang, items=pretty))
        return "\n".join(lines)
    if tool == "get_order_totals":
        if not data.get("paid_orders"):
            return say("totals_none", lang)
        lines = [
            say(
                "totals",
                lang,
                orders=how_many(data["paid_orders"]),
                total=data["total_spent"],
                month=data["spent_this_month"],
            )
        ]
        for service, v in (data.get("by_service") or {}).items():
            lines.append(f"• {service}: {how_many(v['orders'])}, {v['spent']}")
        if data.get("refunded"):
            lines.append(say("refunded", lang, amount=data["refunded"]))
        if data.get("favourite"):
            lines.append(say("favourite", lang, name=data["favourite"]))
        return "\n".join(lines)
    if tool == "plan_meal_within_budget":
        plans = data.get("plans") or []
        if not plans:
            extra = (
                f" Cheapest possible: {data['cheapest_possible_total']}."
                if data.get("cheapest_possible_total")
                else ""
            )
            why = "".join(f" {note}." for note in data.get("notes") or [])
            return say("plans_none", lang) + why + extra
        lines = [say("plans", lang)]
        for i, plan in enumerate(plans, start=1):
            items = ", ".join(plan["items"])
            eta = f", arrives around {plan['arrives_around']}" if plan.get("arrives_around") else ""
            lines.append(f"{i}. {plan['restaurant']}: {items}. Total {plan['total']}{eta}.")
        lines.append(say("plans_pick", lang))
        return "\n".join(lines)
    if tool in ("create_order_draft", "reorder"):
        warning = f"{data['allergy_warning']}\n" if data.get("allergy_warning") else ""
        if data.get("not_sold_any_more"):
            warning += say("not_in_it", lang, what=", ".join(data["not_sold_any_more"])) + "\n"
        small = data.get("service_fee_includes")
        return warning + say(
            "draft",
            lang,
            code=data.get("short_code"),
            restaurant=data.get("restaurant"),
            items=", ".join(data.get("items") or []),
            total=data.get("total"),
            delivery=data.get("delivery_fee"),
            service=f"{data.get('service_fee')}{f' with {small}' if small else ''}",
            vat=data.get("vat"),
        )
    if tool in ("confirm_order", "book_parcel"):
        return say("paylink", lang, amount=data.get("amount"))
    if tool == "search_food_items":
        items = data.get("items") or []
        if not items and data.get("sold_out"):
            return say("only_sold_out", lang, what=", ".join(data["sold_out"][:3]))
        if not items:
            return say("found_none", lang)
        lines = [say("found", lang)]
        for it in items[:5]:
            contains = f"contains {', '.join(it['contains'])}" if it.get("contains") else None
            about = ", ".join(x for x in (it.get("stock"), contains) if x)
            shop = f". {it['no_orders_now']}" if it.get("no_orders_now") else ""
            lines.append(
                f"• {it['name']}: {it['price']} at {it['restaurant']}{f' ({about})' if about else ''}{shop}"
            )
        lines.append(say("found_next", lang))
        return "\n".join(lines)
    if tool == "search_restaurants":
        rows, favourites = data.get("restaurants") or [], data.get("favourites")
        if favourites == 0:
            return say("favourites_none", lang)
        if not rows:
            return say("favourites_far" if favourites else "shop_unknown", lang)
        lines = [say("favourites" if favourites else "found", lang)]
        for r in rows:
            now = r.get("no_orders_now") or ", ".join([say("takes_orders", lang), *_how_soon(r)])
            lines.append(f"• {r['name']} ({r['area']}): {now}")
        return "\n".join(lines)
    if tool == "find_nearby_restaurants":
        near = data.get("near") or "your address"
        rows = data.get("restaurants") or []
        if not rows:
            return say("nearby_none", lang, near=near)
        lines = [
            say("nearby", lang, near=near, order=_SORT_LABEL.get(data.get("sorted_by", ""), "closest first"))
        ]
        for r in rows:
            rated = r["rating"] if isinstance(r["rating"], str) else f"rated {r['rating']}"
            now = r.get("no_orders_now") or ", ".join([*_how_soon(r), rated])
            lines.append(f"• {r['name']} ({r['area']}): {now}")
        lines.append(say("nearby_note", lang))
        return "\n".join(lines)
    if tool == "compare_delivery_times":
        rows = data.get("comparison") or []
        lines = [f"{r['name']}: {r.get('no_orders_now') or ', '.join(_how_soon(r))}" for r in rows]
        if data.get("fastest"):
            lines.insert(0, f"Fastest to {data.get('near') or 'you'}: {data['fastest']}.")
        lines.append(say("nearby_note", lang))
        return "\n".join(lines)
    if tool in ("get_order_status", "get_delivery_tracking", "cancel_order", "answer_sold_out_question"):
        if data.get("message") == "No orders yet" or not data:
            if data.get("group_orders"):
                return _groups_text(data["group_orders"], lang)
            return say("refund_none" if data.get("no_refund") else "no_orders", lang)
        first = [data["decided"]] if data.get("decided") else []
        if data.get("please_choose"):
            question, *more = data["please_choose"]
            first.append(question_text(question, lang))
            if more:
                first.append(say("choose_next", lang, texts=" ".join(q["text"] for q in more)))
        what = _what_it_is(data)
        label = data.get("status_label") or data.get("status", "")
        parts = [say("status", lang, what=what if lang == "pcm" else what[0].upper() + what[1:], label=label)]
        if data.get("pay_on_screen"):
            parts.append(say(f"pay_{data['pay_on_screen']}", lang))
        if data.get("rider_is_there"):
            package = data.get("service") in ("parcel", "waybill")
            parts.append(say("rider_at_drop_off" if package else "rider_outside", lang))
        parts += [data[k] for k in ("called_off", "waiting") if data.get(k)]  # in the API's own words
        parts += data.get("changes") or []
        if data.get("waiting") and data.get("can_cancel"):
            parts.append(say("cancel_hint", lang))
        if data.get("estimated_arrival"):
            key = "ready" if data.get("fulfillment") == "pickup" else "eta"
            parts.append(say(key, lang, time=data["estimated_arrival"]))
            if data.get("late") and data.get("promised_arrival"):
                parts.append(say("late", lang, time=data["promised_arrival"]))
        if data.get("rider") and data.get("status") in ("rider_assigned", "picked_up", "in_transit"):
            parts.append(say("rider", lang, name=data["rider"]))
        parts += refund_news(data, lang, text)
        if _did_not_say_what(text):
            parts.append(say("tell_us", lang))
        return "\n".join([*first, " ".join(parts)])
    if tool == "open_screen":
        if _RECEIPT.search(text.lower()):
            return say("receipt", lang)
        if data.get("shown_button") != "Send a package" and _FOR_THE_RIDER.search(text):
            return say("for_the_rider", lang)
        if data.get("shown_button") == "Open my profile" and _ALLERGIC_TO.search(text.lower()):
            return say("allergies", lang)
        if data.get("shown_button") == "Send a package":
            about_the_buyer = _HOW_TO_PAY.search(text) and _SELLER.search(text)
            return say("buyer_pays" if about_the_buyer else "parcel", lang)
        return say("button", lang)
    if tool == "get_plus_membership":
        if data.get("member"):
            return say(
                "plus_member",
                lang,
                until=data.get("member_until"),
                saved=data.get("saved_so_far"),
            )
        if data.get("available") is False:
            return say("plus_off", lang)
        lines = [say("plus_join", lang, price=data.get("price"))]
        lines += [f"• {b}" for b in data.get("benefits") or []]
        lines.append(say("plus_tap", lang))
        return "\n".join(lines)
    if tool == "get_rewards":
        lines = [
            say(
                "rewards_points",
                lang,
                points=data.get("points"),
                worth=data.get("points_worth"),
                rate=data.get("earn_rate"),
            )
        ]
        if data.get("redeemable_points"):
            lines.append(
                say("rewards_ready", lang, points=data["redeemable_points"], rule=data.get("redeem_rule"))
            )
        else:
            lines.append(
                say(
                    "rewards_next",
                    lang,
                    left=data.get("points_to_next_reward"),
                    worth=data.get("next_reward_worth"),
                )
            )
        code = data.get("referral_code")
        invite = [say("rewards_referral", lang, code=code) if code else None, data.get("invitation")]
        lines.append(" ".join(text for text in invite if text))
        if data.get("vouchers"):
            lines.append(say("rewards_vouchers", lang))
            lines += [
                f"• {v['code']}: {v['worth']} off orders from {v['min_order']}" for v in data["vouchers"]
            ]
        return "\n".join(lines)
    if tool == "get_group_orders":
        rows = data.get("group_orders") or []
        if not rows:
            return say("group_none", lang)
        return _groups_text(rows, lang)
    if tool == "search_help_articles":
        found = data.get("articles") or []
        if not found:
            return say("unknown", lang)
        return f"{found[0]['body']} {say('tell_us', lang)}" if _did_not_say_what(text) else found[0]["body"]
    if tool == "get_waybill_options":
        if data.get("same_city") or data.get("available") is False:
            return data.get("message", "")
        lines = [say("waybill_routes", lang, origin=data.get("from"))]
        for d in data.get("destinations") or []:
            how = (
                "door delivery"
                if d.get("door_delivery")
                else "collect at " + ", ".join(d.get("collection_points") or [])
            )
            lines.append(f"• {d['to']}: from {d['price_from']}, {d['transit']} ({how})")
        lines.append(say("waybill_book", lang))
        return "\n".join(lines)
    if tool == "track_waybill":
        if data.get("message") == "No waybills yet":
            return say("waybill_none", lang)
        out = say(
            "waybill_done" if data.get("delivered") else "waybill_track",
            lang,
            code=data.get("tracking_code"),
            route=data.get("route"),
            status=data.get("status"),
            eta=data.get("expected"),
        )
        if data.get("collection_point"):
            out += " " + say("waybill_collect", lang, place=data["collection_point"])
        return out
    if tool == "get_support_contacts":
        ways = [say(f"support_{k}", lang, v=data[k]) for k in ("whatsapp", "phone", "email") if data.get(k)]
        out = say("support_tab_only", lang)
        if ways:
            joined = ways[0] if len(ways) == 1 else ", ".join(ways[:-1]) + " or " + ways[-1]
            out = say("support", lang, ways=joined, hours=data.get("hours"))
        if ways and data.get("note"):
            out += " " + say("support_placeholder", lang)
        return f"{out} {say('tell_us', lang)}" if _did_not_say_what(text) else out
    if tool == "get_payment_status":
        status = data.get("status", "")
        if data.get("group_order"):
            stands = "\n".join([say("pay_group", lang), _group_line(data["group_order"], lang)])
            return "\n".join([stands, *refund_news(data, lang, text)])
        if data.get("refunds"):
            paid = status == "succeeded" and data.get("amount")
            came = [say("payment_came", lang, amount=paid)] if paid else []
            return " ".join([*came, *refund_news(data, lang, text)])
        return say(_PAYMENTS.get(status, "payment_waits"), lang)
    if tool == "create_support_ticket":
        sent = [say("request_sent", lang, reference=data.get("reference")), data.get("when_we_answer")]
        return " ".join([*(s for s in sent if s), say("request_follow", lang)])
    if tool == "get_my_requests":
        requests = data.get("requests") or []
        if not requests:
            return say("requests_none", lang)
        return "\n".join([*(_request_text(r, lang) for r in requests), say("request_more", lang)])
    if tool in _TEAM_TEXTS:
        return "\n".join(_TEAM_TEXTS[tool](data, lang))
    return say("button", lang) if data.get("shown_button") else data.get("message") or "Done."


def _what_it_is(order: dict[str, Any]) -> str:
    """'order K7M2QX from Jollof Junction', 'package K7M2QX from Ada'."""
    code = order.get("short_code") or order.get("order_id") or ""
    return order_name(code, order.get("restaurant"), order.get("service"))


def _another_kind(order: dict[str, Any], p: str) -> str | None:
    """'package' or 'waybill' when they speak of one, and this order is something else."""
    named = re.search(r"\b(waybill|package|parcel)\b", p)
    kind = named and named.group(1).replace("parcel", "package")
    return kind if kind and order.get("order_id") and not _what_it_is(order).startswith(kind) else None


def _also(data: dict[str, Any], lang: Lang) -> list[str]:
    """What else they wait for, next to the order that they hear of."""
    if not data.get("order_id"):
        return []
    others, groups = data.get("others_going_on") or [], data.get("group_orders")
    lines = [f"• {o['what'][:1].upper()}{o['what'][1:]}: {o['stands']}" for o in others]
    return [
        *([say("also", lang)] if lines else []),
        *lines,
        *([_groups_text(groups, lang)] if groups else []),
    ]


def _groups_text(groups: list[dict[str, Any]], lang: Lang) -> str:
    return "\n".join([say("group_list", lang), *(_group_line(g, lang) for g in groups)])


def _group_line(group: dict[str, Any], lang: Lang) -> str:
    extra = f", about {group['estimated_arrival']}" if group.get("estimated_arrival") else ""
    extra += f", code {group['join_code']}" if group.get("join_code") else ""
    share = f", your share {group['your_share']}" if group.get("your_share") else ""
    owed = ""
    if group.get("still_to_pay"):
        who = ", ".join(group["not_paid_yet"])
        owed = say("group_owed", lang, rest=group["still_to_pay"], time=group["pay_by"], who=who)
    return f"• {group['store']}: {group['status']}{extra}{share}{owed}"


def _how_soon(shop: dict[str, Any]) -> list[str]:
    """How long a delivery from this shop takes, how far away it is and what the delivery costs, as far as that is known."""
    bits = [
        f"about {shop['eta_minutes']} min" if shop.get("eta_minutes") is not None else None,
        f"{shop['road_distance_km']} km away" if shop.get("road_distance_km") is not None else None,
        f"delivery {shop['delivery_fee']}" if shop.get("delivery_fee") else None,
    ]
    return [b for b in bits if b]


def _request_text(request: dict[str, Any], lang: Lang) -> str:
    """One request to our team: how it stands, what our team answered last, its refund and when we answer."""
    about = request["about"]
    if request.get("order_code"):
        about = say("about_order", lang, about=about, code=request["order_code"])
    parts = [
        say("request", lang, reference=request["reference"], about=about, status=request["status_label"])
    ]
    if request.get("our_last_answer"):
        parts.append(say("team_wrote", lang, text=request["our_last_answer"]))
    if request.get("refund"):
        parts.append(say("refund_of", lang, **request["refund"]))
    if request.get("when_we_answer"):
        parts.append(request["when_we_answer"])
    return " ".join(parts)


# ------------------------------------------------------------------------------------------------ for our own people
_WAITS_FOR_US = {
    "open_tickets": "requests",
    "overdue_tickets": "overdue requests",
    "pending_refunds": "refunds to decide",
    "stopped_refunds": "refunds that need bank details or did not go through",
    "flagged_payments": "flagged payments",
    "pending_applications": "applications",
}


def _each(counts: dict[str, Any] | None) -> str:
    """'44 received, 40 accepted': what there is none of is left out."""
    return ", ".join(f"{n} {name.replace('_', ' ')}" for name, n in (counts or {}).items() if n)


def _by_priority(counts: dict[str, int] | None) -> str:
    """'2 urgent, 1 high': the API names the least urgent first."""
    return _each(dict(reversed((counts or {}).items())))


def _overview_text(data: dict[str, Any], lang: Lang) -> list[str]:
    now = {"orders": data["orders_today"], "active": data["active_orders"]}
    lines = [say("team_today", lang, **now, online=data["riders_online"], busy=data["riders_busy"])]
    if alerts := _by_priority(data.get("open_alerts")):
        lines.append(say("team_alerts", lang, counts=alerts))
    waits = ", ".join(f"{name}: {data[key]}" for key, name in _WAITS_FOR_US.items() if data.get(key))
    lines.append(say("team_waits", lang, what=waits) if waits else say("team_nothing_waits", lang))
    if late := data.get("waiting_for_a_rider"):
        orders = ", ".join(f"{o['order_code']} from {o['shop']} since {o['since']}" for o in late[:5])
        lines.append(say("team_no_rider", lang, orders=orders))
    return lines


def _alerts_text(data: dict[str, Any], lang: Lang) -> list[str]:
    alerts = data.get("alerts") or []
    if not alerts:
        return [say("team_no_alerts", lang)]
    return [
        say("team_alerts", lang, counts=_by_priority(data.get("counts"))),
        *(f"• {a['title']} ({a['priority']}, {a['minutes']} min): {a['text']}" for a in alerts[:5]),
    ]


def _team_refund_line(refund: dict[str, Any]) -> str:
    """One refund: '• ₦3,000 for order K7M2QX waits for a decision: Something is missing (asked for 2:10 PM by Sade)'."""
    order = refund.get("order_code") or refund.get("order_id")
    asked = f"asked for {refund['asked_for']}" + (
        f" by {refund['asked_for_by']}" if refund.get("asked_for_by") else ""
    )
    why = f": {refund['why']}" if refund.get("why") else ""
    wrong = f". {refund['what_went_wrong']}" if refund.get("what_went_wrong") else ""
    return f"• {refund['amount']}{f' for order {order}' if order else ''} {refund['stands']}{why} ({asked}){wrong}"


def _refunds_text(data: dict[str, Any], lang: Lang) -> list[str]:
    counts = {k: data[k] for k in ("to_decide", "need_bank_details", "did_not_go_through", "on_their_way")}
    return [say("team_refunds", lang, **counts), *(_team_refund_line(r) for r in data["refunds"][:5])]


def _team_request_line(request: dict[str, Any]) -> str:
    about = [request["reference"], request["about"]]
    about += [f"order {request['order_code']}"] if request.get("order_code") else []
    about += [request["shop"]] if request.get("shop") else []
    marks = ("emergency", "overdue", "passed_on")
    stands = [k.replace("_", " ") for k in marks if request.get(k)] or [request["status"].replace("_", " ")]
    stands += [f"with {request['with']}"] if request.get("with") else []
    stands += [f"waits since {request['waiting_since']}"] if request.get("waiting_since") else []
    return f"• {', '.join(about)}: {', '.join(stands)}"


def _team_requests_text(data: dict[str, Any], lang: Lang) -> list[str]:
    lines = [_team_request_line(r) for r in (data.get("requests") or [])[:5]]
    if "overdue" not in data:  # asked for by its number
        return lines or [say("team_no_request", lang)]
    counts = {k: data[k] for k in ("count", "overdue", "passed_on", "with_nobody")}
    return [say("team_requests", lang, **counts), *lines]


def _riders_text(data: dict[str, Any], lang: Lang) -> list[str]:
    riders = [
        f"• {r['name']} ({r['vehicle']}), deliveries now: {r['active_deliveries']}"
        for r in data["riders"][:10]
    ]
    return [say("team_riders", lang, online=data["online"]), *riders]


def _customer_text(data: dict[str, Any], lang: Lang) -> list[str]:
    counts = {k: data[k] for k in ("orders", "completed")} | {
        "called_off": data["called_off_by_the_customer"]
    }
    block = data.get("blocked")
    return [
        say("team_customer", lang, code=data["order_code"], **counts),
        say("team_blocked", lang, **block) if block else say("team_not_blocked", lang),
        *(
            f"• {r['reference']}, {r['about']}: {r['status'].replace('_', ' ')} (sent {r['sent']})"
            for r in data.get("latest_requests") or []
        ),
        *(_team_refund_line(r) for r in data.get("latest_refunds") or []),
    ]


def _shop_text(data: dict[str, Any], lang: Lang) -> list[str]:
    score, rates = data["score_out_of_100"], ("acceptance_rate", "keeping_rate", "late_rate", "correct_rate")
    facts = {
        "Score": f"{score} out of 100" if isinstance(score, int | float) else score,
        "Orders": _each(data.get("orders")),
        "Rates": ", ".join(f"{k.removesuffix('_rate')} {data[k]}" for k in rates if data.get(k)),
        "Called off because": ", ".join(
            f"{r['text']} ({r['count']})" for r in data.get("why_orders_were_called_off") or []
        ),
        "Complaints": _each(data.get("complaints")),
        "Rating": f"{data['rating']} from {data['ratings']}" if data.get("ratings") else "",
        "Counted against it": ", ".join(
            f"{o['order_code']} ({o['why']})"
            for o in data.get("orders_that_count_against_it") or []
            if not o.get("left_out")
        ),
    }
    about = say("team_shop", lang, shop=data["shop"], area=data["area"], days=data["days"])
    return [about, *(f"• {name}: {said}" for name, said in facts.items() if said)]


_TEAM_TEXTS = {
    "get_admin_overview": _overview_text,
    "list_open_alerts": _alerts_text,
    "list_pending_refunds": _refunds_text,
    "list_open_tickets": _team_requests_text,
    "get_available_riders": _riders_text,
    "get_customer_figures": _customer_text,
    "get_shop_record": _shop_text,
}


_PAYMENTS = {
    "succeeded": "payment_in",
    "flagged": "payment_checked",
    "failed": "payment_failed",
    "abandoned": "payment_failed",
}


def refund_news(data: dict[str, Any], lang: Lang, text: str) -> list[str]:
    """How the refunds of an order are getting on, in the API's own words. Only without any does somebody who asks hear how
    refunds work, and nobody is ever told a day of ours."""
    refunds = data.get("refunds") or []
    said = [say("refund_of", lang, amount=r["amount"], text=r["text"]) for r in refunds]
    asks = re.search(_MONEY_BACK, text) or _BANK_DETAILS.search(text)
    if not refunds and asks:
        if data.get("refunds_unread"):
            said.append(say("refund_unread", lang))
        elif data.get("no_refund"):
            said.append(say("refund_none", lang))
        else:
            said.append(say("refund", lang))
    if _BANK_DETAILS.search(text) and not any(r.get("bank_details_missing") for r in refunds):
        said.append(say("bank_details_later", lang))
    return said


_REFUND_NEWS = {"get_order_status", "get_payment_status"}
_OFFERS = {"plan_meal_within_budget", "create_order_draft", "get_parcel_quote", "reorder"}
_CLOSERS = {"confirm_order", "book_parcel", "cancel_order", "answer_sold_out_question"}
# Each about one placed order.
_ORDER_NEWS = {"get_order_status", "get_delivery_tracking", "confirm_order", "answer_sold_out_question"}


def _latest(history: list[AnyMessage], names: set[str]) -> tuple[str | None, dict[str, Any]]:
    """The most recent successful result of one of `names` (errors and declined approvals are skipped)."""
    for msg in reversed(history):
        if isinstance(msg, ToolMessage) and msg.name in names:
            payload = _payload(msg)
            if "error" not in payload and not payload.get("declined"):
                return msg.name, payload
    return None, {}


def _order_with_a_question(history: list[AnyMessage]) -> dict[str, Any]:
    """The order that was last spoken of, for the question about it that is still open. Not when something else was offered
    since, or when the answer came too late: then the order is read again."""
    for msg in reversed(history):
        if not isinstance(msg, ToolMessage) or msg.name not in _OFFERS | _ORDER_NEWS:
            continue
        payload = _payload(msg)
        if "error" in payload:
            if msg.name == "answer_sold_out_question":
                return {}
        elif not payload.get("declined"):
            return (payload.get("data") or {}) if msg.name in _ORDER_NEWS else {}
    return {}


def problem(p: str) -> str | None:
    """What went wrong with something they got, as a request to our team calls it."""
    return next((category for category, rx in _PROBLEMS if rx.search(p)), None)


def _did_not_say_what(p: str) -> bool:
    """They want their money back or complain, and what was wrong is still to be said."""
    said = problem(p) or any(rx.search(p) for rx in (_MY_REFUND, _BANK_DETAILS, _NEVER_CAME, _CANCEL))
    return bool(_UNHAPPY.search(p)) and not said


# Orders that have come (or were to come) to an end with the customer: what went wrong is about one of these.
_CAME = frozenset({"delivered", "completed", "partially_refunded", "refund_pending", "refunded", "disputed"})


def named_order(text: str) -> str | None:
    """The code of the order that a message names: '55ZPQV'. Other words can look like one ('status', '2packs', 'SUNDAY')."""
    for m in _NAMED_ORDER.finditer(text):
        word = m[2]
        if any(c.isdigit() for c in word):
            if not (word.isdigit() or re.fullmatch(r"\d[a-z]{5}", word)):
                return word.upper()
        elif "#" in m[0] or ((m[1] or "").lower() == "order" and word.isupper() and not text.isupper()):
            return word.upper()
    return None


def _order_it_is_about(listed: dict[str, Any], p: str, *, from_a_shop: bool = False) -> dict[str, Any] | None:
    """Of the orders in the list (the newest first): the one whose code the message names, else the last one that came, else
    the last one that was paid."""
    paid = [o for o in listed.get("orders") or [] if o["status"] not in ("draft", "pending_payment")]
    if from_a_shop:
        paid = [o for o in paid if o.get("service") not in ("parcel", "waybill")]
    words = set(re.findall(r"[a-z0-9]+", p))
    if named := next((o for o in paid if o["short_code"].lower() in words), None):
        return named
    kept = [o for o in paid if not o.get("called_off")]
    return next((o for o in kept if o["status"] in _CAME), None) or next(iter(kept), None)


def _request_to_send(history: list[AnyMessage]) -> dict[str, Any] | None:
    """What our team would get, when the last thing Yummy said was the question whether to send it."""
    at = max((i for i, m in enumerate(history) if isinstance(m, HumanMessage)), default=-1)
    if at < 0:
        return None
    words = str(history[at].content)
    p = plain(words)
    category = problem(p)
    listed = next(
        (m for m in history[at:] if isinstance(m, ToolMessage) and m.name == "list_my_orders"), None
    )
    order = _order_it_is_about(_payload(listed).get("data") or {}, p) if category and listed else None
    return (
        {"category": category, "description": words[:1500], "order_id": order["order_id"]} if order else None
    )


def _latest_offer(history: list[AnyMessage]) -> tuple[str | None, dict[str, Any]]:
    """The latest open offer; an offer is closed once it was confirmed/booked/cancelled or explicitly declined."""
    for msg in reversed(history):
        if not isinstance(msg, ToolMessage):
            continue
        payload = _payload(msg)
        if msg.name in _CLOSERS or payload.get("declined"):
            return None, {}
        if msg.name in _OFFERS and "error" not in payload:
            name = "create_order_draft" if msg.name == "reorder" else msg.name
            return name, payload
    return None, {}


def _first_name(system: SystemMessage | None) -> str:
    if system is None:
        return ""
    m = re.search(r"Signed-in user: ([^;\n]+);", str(system.content))
    name = (m.group(1).strip() if m else "") or ""
    return "" if name.lower() in ("customer", "none") else name.split()[0]


__all__ = [
    "OfflineModels",
    "detect_language",
    "food_needs",
    "nearby_args",
    "parse_budget",
    "parse_deadline",
    "parse_party",
    "render",
]
