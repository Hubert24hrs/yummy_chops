# The reliable-orders upgrade: what had to be tested, and where it is

In December 2026 the owner asked for the platform to avoid what people complain about most with other delivery services in
Nigeria: orders that nobody answers, riders who never come, food that was not delivered, refunds that never arrive. The rules
behind it are in ADR [0040](adr/0040-reliable-orders.md) (orders), [0041](adr/0041-refund-rules-and-daily-check.md) (refunds),
[0042](adr/0042-support-requests.md) (support), [0043](adr/0043-shop-and-rider-records.md) (records),
[0044](adr/0044-reaching-people.md) (notices), [0045](adr/0045-choosing-food.md) (choosing food) and
[0046](adr/0046-sold-out-after-the-order.md) (sold out after the order).

## The 19 situations that must be tested

Two kinds of tests cover each of them. **Journeys** are in `services/api/scripts/e2e_local.py`: they talk to the running
server over the network, like the apps do (`docs/LOCAL_DEVELOPMENT.md`). **Tests** are in `services/api/tests/integration`
and run with every change on GitHub, there also against PostgreSQL.

| # | Situation | What happens | Journey | Tests |
|---|---|---|---|---|
| 1 | A customer places an order | Quote, payment, shop, rider, delivery with the customer's code, settlement | `food_delivery_card` and one for each service | `test_order_lifecycle.py::test_full_delivery_flow` |
| 2 | The shop turns it down | The customer reads why and gets everything back at once; what ran out leaves the menu | `shop_refuses` | `test_refund_journeys.py::test_who_called_it_off_and_why_is_on_the_refund` |
| 3 | The shop does not answer in time | Reminders, then the order ends by itself with a full refund | `nobody_answers` | `test_order_watch.py::test_a_shop_that_does_not_answer` |
| 4 | No rider is found | The search goes on and widens, our team gets an alert, the customer is told and may cancel without cost | `nobody_answers` | `test_order_watch.py::test_no_rider_is_found`, `test_dispatch_recovery.py::test_a_search_that_stopped_goes_on_and_looks_further` |
| 5 | A rider takes an order and gives it back | It needs a reason, counts in the rider's record, and the next one is asked at once | `rider_drops_out` | `test_calling_riders.py::test_a_job_handed_back_goes_to_another_rider` |
| 6 | Another rider gets it by itself | Also when a rider never comes to the shop | `rider_drops_out` | `test_order_watch.py::test_a_rider_who_does_not_come_is_replaced`, `test_calling_riders.py::test_only_one_of_two_riders_gets_the_job` |
| 7 | Something is sold out after the order | The customer is asked, or it is done as they chose at checkout | `sold_out_after_ordering` | `test_order_changes.py::test_something_else_comes_instead`, `test_order_changes.py::test_they_said_so_at_checkout` |
| 8 | The customer does not want the replacement | It is left out and paid back; without an answer too | `sold_out_after_ordering`, `nobody_answers` | `test_order_changes.py::test_the_customer_does_not_want_anything_instead`, `test_order_changes.py::test_nobody_answers` |
| 9 | Paid, but there is no order | See the note below | `payments_that_go_wrong` | `test_money_fixes.py::test_the_sweep_restarts_refunds_and_refunds_late_payments_whose_event_was_lost`, `test_refund_journeys.py::test_the_daily_check_finds_what_does_not_match` |
| 10 | A payment is reported several times | It counts once | `payments_that_go_wrong` | `test_payments_and_refunds.py::test_duplicate_webhooks_post_once` |
| 11 | A refund of a part | The rules say what a missing or wrong thing gives back and who bears it; finance decides | `missing_and_wrong_food` | `test_refund_journeys.py::test_the_rules_propose_a_refund_for_single_things`, `test_refund_journeys.py::test_an_amount_by_hand_is_never_more_than_what_is_left` |
| 12 | A refund fails | It is never shown as paid; it is tried again, or finance finishes it; never paid twice | The sandbox can't fail this way: tests only | `test_money_fixes.py::test_finance_can_try_a_failed_refund_again`, `test_money_fixes.py::test_a_refund_the_provider_did_not_answer_stays_processing`, `test_money_fixes.py::test_finance_settles_a_refund_the_provider_never_answered` |
| 13 | Something was missing | The customer names it, may add a photo, gets a number to ask by, and sees each step | `missing_and_wrong_food` | `test_support_tickets.py::test_a_complaint_names_the_things_and_reaches_the_shop`, `test_support_tickets.py::test_a_refund_shows_on_its_ticket` |
| 14 | Something was wrong | The same; "not solved" opens it again | `missing_and_wrong_food` | `test_support_tickets.py::test_not_solved_after_all` |
| 15 | "Delivered", but nothing came | The order goes under review and our team gets a request with the customer's words; everything goes back, or the order stands. Without a decision an alert opens | `delivered_but_not_received` | `test_support_tickets.py::test_an_order_that_never_came`, `test_order_watch.py::test_an_order_under_review_is_not_forgotten` |
| 16 | The customer's connection is bad | The same order or payment sent again is still one | `payments_that_go_wrong` | `test_platform.py::test_idempotency_key_rules`, `test_support_tickets.py::test_a_ticket_sent_twice_is_one` |
| 17 | The rider's connection is lost on the way | Steps are kept on the phone and count from when they were tapped; repeated ones count once | `rider_drops_out` | `test_rider_steps.py::test_a_tap_without_a_connection_keeps_its_time`, `test_rider_steps.py::test_lost_answers_do_not_hurt` |
| 18 | The team helps an order along | Another rider, or a step by hand; "delivered" only with a confirmation; all of it on record | `the_team_steps_in` | `test_team_steps.py::test_a_delayed_order_is_helped_along`, `test_team_steps.py::test_nothing_is_delivered_without_a_confirmation` |
| 19 | Somebody tries pages that are not theirs | Refused, whoever they are: every route is tried signed out, as another customer, shop, rider and as each kind of staff | `access_control` | `test_every_route.py::test_the_command_centre_is_for_the_people_who_need_it`, `test_every_route.py::test_what_belongs_to_one_customer_is_nobody_elses`, `test_every_route.py::test_ones_own_shop_is_no_way_into_another` |

**Situation 9.** Here an order is made before anybody pays, so a payment never waits for its order. What can go wrong is one of
these, and each has a test: the message that a payment arrived is lost (every ten minutes the server asks the payment provider
itself, and every five minutes it looks for paid orders that did not move on); the money arrives after the order was called off
or its time was over (it goes back by itself); the amount is not the right one, or it is paid twice (it goes back, and finance
sees it). Every night the provider's list of payments and refunds is compared with our books.
