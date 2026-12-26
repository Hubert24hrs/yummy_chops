# AI Multi-Agent System (`services/agents`)

The AI service is a separately deployed LangGraph application (Cloud Run). It never touches a
database that holds business data: every action is a **typed tool** that calls `gudmeal-api` with the
end user's Firebase ID token, so the API re-applies authentication, RBAC, ownership checks, pricing and
the order state machine. The model can plan; only the backend can act.

## Graph

```mermaid
flowchart TD
  START((start)) --> guard["input_guard<br/>size limits · injection heuristics"]
  guard -->|blocked| respond
  guard --> router["router<br/>structured RouteDecision<br/>(LLM + deterministic fallback)"]
  router --> agent["specialist agent<br/>(Customer · Restaurant · Delivery · Payment ·<br/>Support · Growth · Admin · Analytics)"]
  agent -->|tool calls| tools["tool_executor<br/>validate · authorise · rate-limit ·<br/>idempotency · audit · timeout"]
  tools -->|needs confirmation| approval{{"interrupt()<br/>human approval"}}
  approval -->|approved| tools
  approval -->|declined| agent
  tools --> agent
  agent -->|final answer| respond["respond<br/>structured AgentReply"]
  respond --> END((end))
```

- **State**: `messages`, `principal` (uid, roles, restaurant ids — injected by the server, never by the model),
  `active_agent`, `route_reason`, `pending_approval`, `tool_results`, `usage`.
- **Router**: Gemini with structured output (`RouteDecision`), validated by Pydantic. Falls back to a
  deterministic role + keyword router if the model errors or returns an agent the user may not use.
- **Specialist agents**: each has a system prompt and an allow-list of tools; the tool list is further
  filtered by the principal's roles before it is bound to the model.
- **Tool executor**: a custom node (not the prebuilt `ToolNode`) so every call goes through the registry
  pipeline: Pydantic argument validation → role permission → per-user rate limit → approval gate →
  timeout → API call with idempotency key → audit log → result validation.
- **Approval**: tools flagged `requires_approval` (e.g. `confirm_order`, `request_refund_review`,
  admin actions) pause the graph with `interrupt()` and a server-computed summary (e.g. exact quote total).
  The client resumes with `Command(resume={"approved": bool})`.

## Persistence & memory

| Memory | Mechanism | Isolation |
|---|---|---|
| Short-term (thread) | LangGraph checkpointer — `AsyncPostgresSaver` in cloud, SQLite/in-memory locally | `thread_id` is server-generated and bound to the owner's uid in `agent_threads`; every request checks ownership |
| Long-term (preferences) | `customer_profiles` via API tools (`get_my_preferences`, `update_my_preferences`) | API enforces owner-only access |
| Summaries | `agent_conversations/{thread}` (title, short summary) | owner-only rules; no payment data is ever stored |

## Model strategy

- Provider: Google Gemini via `langchain-google-genai`; model id from `GEMINI_MODEL`
  (fallback model from `GEMINI_FALLBACK_MODEL`). Production pins a stable model id verified with
  `scripts/check_gemini_models.py`.
- Usage & cost: token usage from each response's `usage_metadata`, priced with env-configured rates,
  stored per run in `agent_usage` and exposed to the Command Centre.
- Observability: LangSmith tracing when `LANGSMITH_TRACING=true`; structured logs otherwise.
- Deterministic fallbacks: the budget meal planner, quotes, totals, ETAs and dispatch scoring are
  backend algorithms. If Gemini is unavailable the router falls back to rules and the assistant returns
  a safe message plus deep links into the normal ordering UI.

## Agents and their tools (summary)

| Agent | Who can use it | Example tools |
|---|---|---|
| Customer | customers | `search_restaurants`, `search_food_items`, `get_restaurant_menu`, `plan_meal_within_budget`, `create_order_draft`, `confirm_order` (approval), `get_order_status`, `answer_sold_out_question` (approval), `cancel_order` (approval), `change_delivery_instructions` (approval), `reorder`, `get_my_requests` |
| Restaurant | restaurant roles | `list_restaurant_orders`, `accept_order`, `add_more_time`, `reject_order` and `set_item_availability` (all with approval), `get_restaurant_analytics` |
| Delivery | customers, operations | `get_delivery_tracking`, `get_group_orders`, `answer_sold_out_question` (approval), `cancel_order` (approval), `change_delivery_instructions` (approval), `list_open_alerts` (team), `get_available_riders` (ops), `request_rider_assignment` (ops, approval) |
| Payment | customers (own), our team | `get_payment_status`, `get_group_orders`, `answer_sold_out_question` (approval), `cancel_order` (approval), `request_refund_review` (approval), `get_my_requests`, `list_pending_refunds` (team) |
| Support | everyone | `get_order_status`, `answer_sold_out_question` (approval), `cancel_order` (approval), `change_delivery_instructions` (approval), `create_support_ticket`, `request_refund_review` (approval), `get_my_requests`, `search_help_articles`, `list_open_tickets` and `get_customer_figures` (support, ops) |
| Growth | customers, marketing | `reorder`, `get_plus_membership`, `get_rewards`, `list_vouchers` (marketing) |
| Admin | our team, except marketing | `get_admin_overview`, `list_open_alerts`, `list_pending_refunds`; `list_open_tickets`, `get_customer_figures` (support, ops); `get_shop_record`, `get_available_riders` (ops) |
| Analytics | restaurant managers, admins | `get_restaurant_analytics`, `get_admin_analytics`, `get_shop_record` (ops) |

## Safety rules enforced in code

- The model never sees or produces authoritative amounts: totals are read from API responses.
- Tools cannot take `user_id`, `customer_id` or `role` arguments; identity comes from the verified token.
- Prompt-injection heuristics on input and on tool results (tool output is wrapped as data).
- Approval cannot be bypassed: `confirm_order` without a matching approved interrupt is rejected.
- Payment card details, PINs and bank account numbers are never requested, stored or logged: checkout happens on the
  provider page, and the bank account for a refund is entered on the page of the order. A card or account number that
  somebody types all the same is taken out of the message before the model or the saved conversation gets it, and
  Yummy says so (`guardrails.py`).
- The same goes for the four digits that hand an order over (delivery and pickup codes). The code of a gate stays, since
  the rider needs it, and so does the one by which an order is called (K7M2QX).

## Yummy: persona, languages and offline mode (2026-11-15)

- **Persona.** Yummy is Yummy Chops' assistant for Order Food, Pharmacy, Beauty & Skin Care, Shop & Groceries, Buy
  Foodstuff and Package Delivery in Lagos and Enugu. It is not a pharmacist or a doctor: no diagnosis, no medicine or
  dose for a symptom, no health claims; for a symptom it opens the matching Pharmacy aisle and lets the customer choose.
  It replies in the customer's language (English, Nigerian Pidgin, Igbo, Yoruba, Hausa), mirroring code-mixing,
  and keeps dish, product and store names exactly as tools return them.
- **New tools** (`tools/services.py`): `list_services`, `get_order_totals` (exact totals from
  `/v1/me/order-summary`), `open_screen` (a button that directs the customer to Food, Beauty, Package Delivery,
  Orders, Support, Profile, a store or an order), `get_support_contacts`, `get_parcel_quote` (free-text addresses
  placed with `/v1/places/resolve`; sender defaults to the signed-in account) and `book_parcel` (approval
  required; creates the order and a payment link). Search tools take `service = food | beauty`.
- **Offline mode** (`offline.py`). Without `GOOGLE_API_KEY` the service uses a deterministic rule-based model
  implementing the same `ModelFactory` protocol, so it runs inside the normal graph and every action still goes
  through validation, permissions, rate limits, audit and approval screens. It detects the language (keyword
  markers), routes by keywords, and handles greetings, services, totals, food and beauty search, tracking,
  support, package delivery (sends the customer to the booking screen) and the budget meal flow
  (plan → draft → approval → payment link), including follow-ups such as “plan 2”, “yes” or “no”. Replies are
  templated: full English and Pidgin; Igbo, Yoruba and Hausa get a localised greeting/acknowledgement and English
  details. All numbers are copied from tool results. `/health` reports `ai_mode: offline | llm`.
- **Paying ([ADR-0038](../adr/0038-everything-paid-in-the-app.md)).** Everything is paid by card, bank transfer or USSD
  on the payment page, and that is Yummy's whole answer to questions about a wallet, topping up, cash or pay on
  delivery. It has no tool that moves money. Offline mode answers these questions, and where a refund goes, in English
  and Pidgin. For somebody who says they have paid it takes the order that still waits for its payment, asks the payment
  provider, and says that the payment is confirmed, or not to pay again while it is being checked.
- **Interstate waybill (phase 3).** Two read-only tools for the customer, delivery and support agents:
  - `get_waybill_options`: destinations from the customer's city, with from-prices, transit days, and door
    delivery or collection points.
  - `track_waybill`: by tracking number, or the customer's latest waybill; it uses the public tracking
    endpoint, so no personal data is involved.

  Booking happens on the app or website screen that Yummy opens (`open_screen` → `waybill`), so no new
  approval-gated tool was needed. Offline mode recognises tracking numbers, “send to Abuja”-style
  questions and “where is my waybill”. As before, every price it states is copied from a tool result.
- **Plus, points and group orders (phase 4).** Three read-only tools for the customer, support and growth
  agents:
  - `get_plus_membership`: price, benefits, membership and savings
  - `get_rewards`: points, redeem steps, personal vouchers, referral code (what it brings, in the API's words, with the
    limit for a month)
  - `get_group_orders`: my groups, status, join code, my share

  `open_screen` gains `plus`, `rewards` and `group`. Yummy never joins Plus, redeems points, applies codes
  or pays shares; the customer does that on the screen Yummy opens. Offline mode answers these questions in
  English and Pidgin.
- **WhatsApp (phase 5, [ADR-0017](../adr/0017-assistant-on-whatsapp.md)).** The API runs Yummy for linked WhatsApp
  numbers through the normal `POST /v1/chat`, with `channel: "whatsapp"` and a short-lived channel token that
  carries only the `customer` role. There are no new tools.
  - **Style.** The `whatsapp` channel adds a prompt hint: short plain-text replies, and approvals answered with
    the Yes/No buttons.
  - **Approvals.** The API turns them into WhatsApp reply buttons. The text comes from the tool's server-side
    preview, which now spells out where the order goes ("Delivering to Lekki Phase 1, Lagos") because WhatsApp has
    no order screen. The street address stays out of the order summaries the model reads.
  - **Shared locations.** A location shared in the chat reaches Yummy as `delivery_address`, so plans, quotes
    and drafts use it instead of the first saved address.
  - **Order channel.** Orders and support tickets Yummy creates in a WhatsApp chat are saved with channel
    `whatsapp`; from the app and website they stay `ai_agent`.
  - **Routing.** Food and budget requests ("I have ₦10,000, find me food for 2") go back to the customer agent
    even mid-way through a growth conversation.
  - **Service identity.** Yummy's tool calls to the API carry a service credential (`INTERNAL_AUTH_MODE`: a
    Google-signed OIDC token in the cloud, the shared secret locally) so they pass App Check. The customer's
    own token is still required on every call.
- **Reliable orders ([ADR-0040](../adr/0040-reliable-orders.md)).** Yummy tells how an order is going in the API's own
  words, and has three new tools: `change_delivery_instructions`, `add_more_time` and `list_open_alerts`.
  - **How an order is going.** `get_order_status` and `get_delivery_tracking` pass on the step, the expected arrival
    (and the promised one when it is late), what the order waits for, why it was called off, the rider's name, and
    whether the customer can still cancel it or change its delivery instructions. What the API does not say is left
    out, so there is nothing to guess. There is no arrival time for an order that is over, is not paid yet, waits to be
    collected or has its rider outside, nor for a waybill, whose days are in `track_waybill`.
  - **Cancelling** goes by the `actions` of the order. When it can't be cancelled nobody is asked to approve anything:
    Yummy gives the API's reason. This is checked again when the approval comes in, because the shop may have accepted
    in the meantime.
  - **Delivery instructions.** `change_delivery_instructions` (approval) changes the text, the number to call or both.
    The approval shows the new text and the one it replaces. The model does not read the old one, and the audit keeps
    neither a text nor a number.
  - **The kitchen.** `list_restaurant_orders` puts the most urgent order first, and in each order the allergies first.
    It has the chosen options, the notes, the minutes left to answer, when the food must be ready and what is late, but
    never the pickup code, a phone number or the customer's name. `add_more_time` (approval) moves the time and tells
    the customer. `reject_order` (approval) also works after accepting, and switches off what is sold out.
  - **Allergies named in a chat** reach the shop as well: a plan writes them in front of the note of its first item, as
    the checkout does, and the approval of the order says so.
  - **Our team.** `list_open_alerts` is read only, for the roles that may see alerts on the API (support, finance,
    operations, super admin). When a rider does not suit an order Yummy says why. Assigning them anyway is only possible
    on the page of the order.
  - **Offline mode** says the same about an order and can cancel it, with the approval. For the delivery instructions
    it opens the page of the order.
- **After the order, and before it** ([ADR-0041](../adr/0041-refund-rules-and-daily-check.md) to
  [ADR-0046](../adr/0046-sold-out-after-the-order.md)). Four new tools: `answer_sold_out_question` (approval),
  `get_my_requests`, `get_customer_figures` and `get_shop_record`. Yummy now has 50 tools.
  - **Refunds** are told in the API's own `text`, word for word, by `get_order_status` and `get_payment_status`. For
    "where is my refund?" (`about_refund`) the newest order that has one is found. When the refunds can't be read, Yummy
    says that, and not that there are none. When the bank needs the customer's account, Yummy opens the page of the
    order, where it is added.
  - **Something is sold out.** While the customer has to choose, `please_choose` comes before anything else that is said
    about the order: the question in the API's words, what the shop says, what the offer contains, every choice with what
    comes back, until when, and what happens without an answer. `answer_sold_out_question` takes the order, the question
    and the choice, never an amount, and Yummy never chooses. The approval says what will happen, from the order as it is
    at that moment; a question that was settled in the meantime is not answered any more.
  - **Requests to our team.** `create_support_ticket` and `request_refund_review` use the categories of the apps and take
    the things it is about by their names (one that is not in the order, or could be several, is asked about). They give
    the number (HELP-7K2M9Q) and when we usually answer. `get_my_requests` says how a request stands, what our team
    answered last and what became of its refund. For a delivery that never came Yummy opens the page of the order, whose
    button puts the order under review at once; a request about it is refused before anybody is asked to approve it. A
    number that somebody sent from their shop or as a rider is answered with the place where the answer is.
  - **What people approve.** The title names the thing: the order with its shop, a package with its sender, a waybill with
    its city, the dish that is marked as sold out, the rider with the order. The message says what will happen. WhatsApp
    shows nothing but these two, so what happens comes first there and the items of a new order last.
  - **Payments.** `get_payment_status` asks the payment provider, also about a page that the customer opened before the
    last one. A cart from several shops is paid at once, so before the money is there no amount is given for one of its
    orders. When friends split the bill it says who has paid, and asks about nobody's share. The payments of an order are
    only for whoever placed it; our team is sent to the Payments page.
  - **Group orders.** `get_group_orders` says how much is still to pay, who has not paid yet and until when. The order of a
    group is on its host's list only, so a friend who asks where their order is hears how the group order is getting on
    (`get_order_status` and `get_delivery_tracking` read it for whoever has no order of their own on its way), and
    somebody without a refund hears that the one of a share is on the page of the group order.
  - **Several orders.** A cart from several shops makes one order for each. "Where is my order?" is about the one that
    waits for an answer, else the newest one on its way, and names the others with how they stand. Whoever names an order
    by its code hears of that one: the two tools that read an order take the code as well as the id.
  - **For another time.** What Yummy orders is made right away. For another day it opens the shop, where the customer
    chooses 'Schedule' at checkout, and never says that something is scheduled. Only a package can be booked for later.
  - **Shops.** One that paused is "not taking orders right now", with the time it goes on, and never "closed". Shops that
    take orders come first, sold-out things are not offered, and "Only 3 left" is said when the API counts them.
    `search_restaurants` also finds the customer's favourites and answers whether a shop is open: one that is looked for
    by its name is found when it takes no orders, too. `reorder` names what is not sold any more.
  - **Not open yet.** While pharmacies wait for their licence ([ADR-0036](../adr/0036-switches-and-audit-rules.md)) a
    search for medicines or pharmacies, and the button to their page, answer `coming_soon`: Yummy says so and offers nothing
    from them. Its fixed texts never name them, so that they are right before and after that day.
  - **Addresses** keep the estate, the house and the gate, in an order as in the approval that changes them. The stop of
    a package has no such fields, so there they are written into its instructions.
  - **The kitchen** hears which orders wait for a customer's choice; they keep their place in the list, since the rest of
    them is still made. When only a part of an order is missing, Yummy points to the button "Something is sold out" on the
    order's card instead of turning the whole order down. A shop's managers get the figures of their own page (what became
    of their orders, complaints, reviews), but no score.
  - **Our team.** `list_pending_refunds` has the refunds that nobody decided about, that need bank details or that did not
    go through, the longest waiting first. `list_open_tickets` has every request that still needs somebody, also the
    overdue ones and those that were passed on, or one by its number. `get_customer_figures` finds a customer only by the
    code of one of their orders, and `get_shop_record` a shop by its name. All of them only read: people decide in the
    Command Centre. They leave out who a customer is, where they live and which account their money goes to, and take
    phone numbers and e-mail addresses out of what people wrote. Each role has the tools that the API lets it use;
    `tests/test_staff.py` compares them with the API's own list.
  - **Offline mode** answers customers and our team about all of this in English and Pidgin. It can also give the
    customer's answer about something sold out (understood in all five languages), send a request to our team and order the
    same again, each as described above. How fees, refunds and the delivery code work it answers with the help articles.
    The kitchen's tools, the analytics, the preferences and the refund review still need a model; a kitchen and our own
    people hear where they find theirs.
