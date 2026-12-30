"""Composition root: builds every adapter and service from Settings and wires events and tasks."""

from __future__ import annotations

import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Any
from urllib.parse import urlsplit

import httpx

from .config import Settings
from .domain.dispatch import DispatchConfig
from .domain.watch import TASK_WATCH_ORDER
from .lan import reachable_base_url
from .ledger.audit import AuditLog
from .ledger.db import Database
from .ledger.idempotency import IdempotencyService
from .ledger.ledger import LedgerService
from .ledger.outbox import OutboxRelay
from .maps import MapsService
from .payments.base import PaymentProvider
from .payments.flutterwave import FlutterwaveProvider
from .payments.paystack import PaystackProvider
from .payments.sandbox import LocalSandboxProvider
from .repositories import DocumentStore, MemoryDocumentStore, Repositories
from .security.auth import AppCheckVerifier, TokenVerifier
from .security.channel_tokens import ChannelTokenVerifier
from .security.rate_limit import RateLimiter
from .services import dispatch as dispatch_mod
from .services import orders as orders_mod
from .services.admin import AdminService, AnalyticsService
from .services.arrivals import Arrivals
from .services.blocks import Blocks
from .services.business import BusinessService
from .services.calls import Calls
from .services.carriers import CarrierService
from .services.catalog import CatalogService
from .services.changes import TASK_CHANGE_ANSWER, OrderChanges
from .services.channels import channels_from
from .services.dispatch import DispatchService
from .services.engagement import (
    ApplicationService,
    MealPlanService,
    ProfileService,
    ReviewService,
)
from .services.files import FileStore, GcsFileStore, LocalFileStore, MemoryFileStore
from .services.group_orders import GroupOrderService
from .services.infra import (
    CloudTasksQueue,
    Emitter,
    EventBus,
    EventHandlers,
    IdentityAdmin,
    InProcessEventBus,
    InProcessTaskQueue,
    PubSubEventBus,
    TaskQueue,
    TaskRouter,
)
from .services.limits import OperationsLimits
from .services.membership import MembershipService
from .services.menu_tools import MenuToolsService
from .services.money_checks import MoneyChecks
from .services.notices import TASK_SEND_NOTICE, FcmSender, Notifier
from .services.orders import OrderService
from .services.parcels import ParcelService
from .services.payments import PaymentService
from .services.people import People
from .services.proofs import Proofs
from .services.quotes import QuoteService
from .services.receipts import ReceiptService
from .services.refunds import RefundService
from .services.reports import ReportService
from .services.rewards import RewardsService
from .services.rider_kyc import RiderKycService
from .services.rider_records import RiderRecords
from .services.shop_records import ShopRecords
from .services.stock import Stock
from .services.support import SupportService
from .services.switches import Switches
from .services.watch import OrderWatch
from .services.waybills import WaybillService
from .services.whatsapp import (
    TASK_WHATSAPP_MESSAGE,
    AgentsClient,
    CloudApiSender,
    SandboxSender,
    WhatsAppService,
)

logger = logging.getLogger(__name__)


@dataclass
class Container:
    settings: Settings
    repos: Repositories
    db: Database
    ledger: LedgerService
    audit: AuditLog
    idempotency: IdempotencyService
    handlers: EventHandlers
    bus: EventBus
    relay: OutboxRelay
    emitter: Emitter
    task_router: TaskRouter
    tasks: TaskQueue
    notifier: Notifier
    identity: IdentityAdmin
    verifier: TokenVerifier
    app_check: AppCheckVerifier | None
    rate_limiter: RateLimiter
    providers: dict[str, PaymentProvider]
    http: httpx.AsyncClient
    switches: Switches
    limits: OperationsLimits
    arrivals: Arrivals
    catalog: CatalogService
    quotes: QuoteService
    parcels: ParcelService
    payments: PaymentService
    carriers: CarrierService
    waybills: WaybillService
    membership: MembershipService
    rewards: RewardsService
    receipts: ReceiptService
    refunds: RefundService
    money_checks: MoneyChecks
    reports: ReportService
    groups: GroupOrderService
    whatsapp: WhatsAppService
    calls: Calls
    orders: OrderService
    changes: OrderChanges
    dispatch: DispatchService
    watch: OrderWatch
    profiles: ProfileService
    applications: ApplicationService
    kyc: RiderKycService
    menu_tools: MenuToolsService
    businesses: BusinessService
    reviews: ReviewService
    support: SupportService
    meal_plans: MealPlanService
    analytics: AnalyticsService
    records: ShopRecords
    rider_records: RiderRecords
    proofs: Proofs
    stock: Stock
    people: People
    admin: AdminService
    maps: MapsService
    sandbox: LocalSandboxProvider | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    async def close(self) -> None:
        await self.http.aclose()
        await self.db.dispose()


def _payment_providers(
    settings: Settings, http: httpx.AsyncClient
) -> tuple[dict[str, PaymentProvider], LocalSandboxProvider | None]:
    providers: dict[str, PaymentProvider] = {}
    if settings.paystack_secret_key:
        providers["paystack"] = PaystackProvider(
            settings.paystack_secret_key.get_secret_value(),
            http=http,
            base_url=settings.paystack_base_url,
            ip_allowlist=settings.paystack_webhook_ip_allowlist,
        )
    if settings.flutterwave_secret_key and settings.flutterwave_secret_hash:
        providers["flutterwave"] = FlutterwaveProvider(
            settings.flutterwave_secret_key.get_secret_value(),
            settings.flutterwave_secret_hash.get_secret_value(),
            http=http,
            base_url=settings.flutterwave_base_url,
        )
    sandbox = None
    if settings.environment in ("local", "test"):
        sandbox = LocalSandboxProvider(
            public_base_url=_sandbox_base_url(settings), signing_secret=secrets.token_hex(32)
        )
        providers[sandbox.name] = sandbox
    return providers, sandbox


def _sandbox_base_url(settings: Settings) -> str | Callable[[], str]:
    """Where the payment sandbox page is served: PUBLIC_BASE_URL, or, with SANDBOX_FOLLOWS_LAN_ADDRESS on (phone
    tests), an address the paying phone can reach: the one it reached this API at (see lan.reachable_base_url)."""
    if not settings.sandbox_follows_lan_address:
        return settings.public_base_url
    port = urlsplit(settings.public_base_url).port or 8000
    return lambda: reachable_base_url(port, settings.public_base_url)


def _file_store(settings: Settings) -> FileStore:
    """Where private files (riders' KYC documents) are kept: see services/files.py."""
    if settings.file_store == "gcs":
        if not settings.storage_bucket:
            raise RuntimeError("FILE_STORE=gcs needs STORAGE_BUCKET")
        return GcsFileStore(settings.storage_bucket)
    if settings.file_store == "local":
        return LocalFileStore(settings.uploads_dir)
    return MemoryFileStore()


def _payment_callback_url(settings: Settings) -> str | Callable[[], str]:
    """Where a card payment page (Paystack, or the sandbox) sends the payer back: PAYMENT_CALLBACK_URL, the
    website's callback page. In phone tests (SANDBOX_FOLLOWS_LAN_ADDRESS) that is this computer's own localhost,
    which the paying phone cannot open, so the payer comes back to this API's "return to the app" page instead
    (/v1/dev/payment-return), at an address the phone can reach."""
    url = settings.payment_callback_url
    if (
        settings.environment not in ("local", "test")
        or not settings.sandbox_follows_lan_address
        or urlsplit(url).hostname not in ("localhost", "127.0.0.1")
    ):
        return url
    port = urlsplit(settings.public_base_url).port or 8000
    return lambda: f"{reachable_base_url(port, settings.public_base_url)}/v1/dev/payment-return"


def _whatsapp_sender(settings: Settings, http: httpx.AsyncClient) -> CloudApiSender | SandboxSender:
    if (
        settings.whatsapp_provider == "cloud"
        and settings.whatsapp_access_token
        and settings.whatsapp_phone_number_id
    ):
        return CloudApiSender(
            http,
            token=settings.whatsapp_access_token.get_secret_value(),
            phone_number_id=settings.whatsapp_phone_number_id,
            version=settings.whatsapp_graph_version,
        )
    return SandboxSender()


async def build_container(
    settings: Settings,
    *,
    store: DocumentStore | None = None,
    db: Database | None = None,
    verifier: TokenVerifier | None = None,
    app_check: AppCheckVerifier | None = None,
    identity: IdentityAdmin | None = None,
    http: httpx.AsyncClient | None = None,
    task_queue: Any = None,
    extra_providers: dict[str, PaymentProvider] | None = None,
    files: FileStore | None = None,
) -> Container:
    settings.validate_for_environment()

    # --- data ----------------------------------------------------------------------------------
    if store is None:
        if settings.data_backend == "firestore":
            from .repositories.firestore_store import FirestoreDocumentStore

            store = FirestoreDocumentStore.from_project(settings.gcp_project_id)
        else:
            store = MemoryDocumentStore()
    repos = Repositories(store)
    if db is None:
        db = Database(settings.database_url, echo=settings.database_echo)
        if settings.environment in ("local", "test") and db.dialect == "sqlite":
            await db.create_all()

    # --- identity --------------------------------------------------------------------------------
    firebase_app = None
    if verifier is None or identity is None or (settings.app_check_enforced and app_check is None):
        from .security.auth import get_firebase_app

        firebase_app = get_firebase_app(settings.firebase_project_id)
    if verifier is None:
        from .security.auth import FirebaseTokenVerifier

        verifier = FirebaseTokenVerifier(firebase_app, check_revoked=settings.check_token_revocation)
    if identity is None:
        from .services.infra import FirebaseIdentityAdmin

        identity = FirebaseIdentityAdmin(firebase_app)
    if settings.app_check_enforced and app_check is None:
        from .security.auth import FirebaseAppCheckVerifier

        app_check = FirebaseAppCheckVerifier(firebase_app)

    # --- async infrastructure ---------------------------------------------------------------------
    handlers = EventHandlers()
    bus: EventBus = (
        PubSubEventBus(settings.gcp_project_id, settings.pubsub_topic)
        if settings.event_bus == "pubsub"
        else InProcessEventBus(handlers)
    )
    task_router = TaskRouter()
    if task_queue is not None:
        tasks = task_queue(task_router) if callable(task_queue) else task_queue
    elif settings.task_queue == "cloudtasks":
        if not settings.cloud_tasks_service_account or not settings.internal_oidc_audience:
            raise RuntimeError("Cloud Tasks requires CLOUD_TASKS_SERVICE_ACCOUNT and INTERNAL_OIDC_AUDIENCE")
        tasks = CloudTasksQueue(
            project_id=settings.gcp_project_id,
            location=settings.cloud_tasks_location,
            queue=settings.cloud_tasks_queue,
            base_url=settings.public_base_url,
            service_account=settings.cloud_tasks_service_account,
            audience=settings.internal_oidc_audience,
        )
    else:
        tasks = InProcessTaskQueue(task_router)

    http = http or httpx.AsyncClient(timeout=settings.payment_http_timeout_seconds)
    maps = MapsService.from_settings(settings, http)
    providers, sandbox = _payment_providers(settings, http)
    providers.update(extra_providers or {})
    default_provider = settings.payment_default_provider
    if default_provider not in providers and sandbox is not None:
        default_provider = sandbox.name

    ledger = LedgerService()
    audit = AuditLog(db)
    relay = OutboxRelay(db, bus)
    emitter = Emitter(bus)
    wa_sender = _whatsapp_sender(settings, http)
    notifier = Notifier(
        repos,
        tasks=tasks,
        sender=FcmSender() if settings.notifier == "fcm" else None,
        channels=channels_from(settings, http, wa_sender),
        identity=identity,
        web_url=settings.public_web_url,
        partner_url=settings.public_partner_url,
    )

    # --- services ----------------------------------------------------------------------------------
    switches = Switches(repos, real=settings.environment in ("staging", "production"))
    limits = OperationsLimits(
        repos,
        audit,
        accept_seconds=settings.restaurant_accept_timeout_seconds,
        call_lead_minutes=settings.dispatch_call_lead_minutes,
        keep_seconds=0 if settings.environment == "test" else 30,
    )
    catalog = CatalogService(repos, switches, limits, audit)
    quotes = QuoteService(repos, switches, ttl_seconds=settings.quote_ttl_seconds, maps=maps)
    blocks = Blocks(repos, settings.code_pepper.get_secret_value())
    payments = PaymentService(
        db=db,
        ledger=ledger,
        audit=audit,
        relay=relay,
        repos=repos,
        blocks=blocks,
        providers=providers,
        default_provider=default_provider,
        callback_url=_payment_callback_url(settings),
        email_fallback_domain=settings.customer_email_fallback_domain,
        refund_auto_approve_limit_kobo=settings.refund_auto_approve_limit_kobo,
        split_exposure_limit_kobo=settings.split_exposure_limit_kobo,
        failover_provider=settings.payment_failover_provider,
    )
    arrivals = Arrivals(repos, limits, maps, notifier)
    orders = OrderService(
        repos,
        quotes,
        emitter=emitter,
        notifier=notifier,
        tasks=tasks,
        payments=payments,
        limits=limits,
        arrivals=arrivals,
        audit=audit,
        blocks=blocks,
        unpaid_order_ttl_seconds=settings.unpaid_order_ttl_seconds,
        code_max_attempts=settings.delivery_code_max_attempts,
    )
    dispatch = DispatchService(
        repos,
        orders,
        tasks=tasks,
        notifier=notifier,
        emitter=emitter,
        limits=limits,
        arrivals=arrivals,
        audit=audit,
        offer_timeout_seconds=settings.dispatch_offer_timeout_seconds,
        reoffer_after_seconds=settings.dispatch_reoffer_seconds,
        config=DispatchConfig(max_pickup_radius_km=settings.dispatch_pickup_radius_km),
        maps=maps,
        call_number=settings.call_masking_number.strip(),
    )
    watch = OrderWatch(repos, db, limits, orders, dispatch, arrivals, notifier, audit)
    records = ShopRecords(repos, payments, limits, audit)
    rider_records = RiderRecords(repos, limits)
    analytics = AnalyticsService(repos, records)
    rate_limiter = RateLimiter()
    file_store = files or _file_store(settings)
    proofs = Proofs(repos, file_store)
    kyc = RiderKycService(repos, file_store, identity, audit, notifier)
    businesses = BusinessService(
        repos, identity, audit, paystack=providers.get("paystack"), notifier=notifier
    )
    support = SupportService(
        repos, orders, payments, audit, notifier, limits=limits, files=file_store, identity=identity
    )
    admin = AdminService(
        repos=repos,
        db=db,
        ledger=ledger,
        audit=audit,
        identity=identity,
        analytics=analytics,
        records=records,
        rider_records=rider_records,
        businesses=businesses,
        notifier=notifier,
        switches=switches,
        dispatch=dispatch,
        watch=watch,
        support=support,
    )
    idempotency = IdempotencyService(db)
    people = People(repos, payments, notifier, identity, audit, admin, blocks)
    waybills = WaybillService(
        repos,
        orders,
        tasks=tasks,
        notifier=notifier,
        audit=audit,
        unpaid_order_ttl_seconds=settings.unpaid_order_ttl_seconds,
        sample_network_bookable=settings.environment in ("local", "test"),
    )
    whatsapp = WhatsAppService(
        repos,
        settings=settings,
        sender=wa_sender,
        agents=AgentsClient(http, settings.agents_base_url),
        tasks=tasks,
        rate_limiter=rate_limiter,
        audit=audit,
        switches=switches,
        to_other_cities=waybills.bookable,
    )
    payments.others_who_may = people.others_who_may  # two people look at money that goes out
    container = Container(
        settings=settings,
        repos=repos,
        db=db,
        ledger=ledger,
        audit=audit,
        idempotency=idempotency,
        handlers=handlers,
        bus=bus,
        relay=relay,
        emitter=emitter,
        task_router=task_router,
        tasks=tasks,
        notifier=notifier,
        identity=identity,
        verifier=ChannelTokenVerifier(settings.channel_token_secret.get_secret_value(), verifier),
        app_check=app_check,
        rate_limiter=rate_limiter,
        providers=providers,
        http=http,
        switches=switches,
        limits=limits,
        arrivals=arrivals,
        catalog=catalog,
        quotes=quotes,
        parcels=ParcelService(repos, maps=maps),
        payments=payments,
        carriers=CarrierService(repos=repos, db=db, ledger=ledger),
        waybills=waybills,
        membership=MembershipService(repos, payments, db=db, ledger=ledger, notifier=notifier),
        rewards=RewardsService(
            repos, payments, notifier=notifier, audit=audit, web_url=settings.public_web_url
        ),
        receipts=ReceiptService(repos, payments),
        refunds=RefundService(repos, payments, orders, businesses, notifier),
        money_checks=MoneyChecks(db, ledger, payments, watch),
        reports=ReportService(db),
        calls=Calls(repos, settings.call_masking_number.strip()),
        whatsapp=whatsapp,
        groups=GroupOrderService(
            repos,
            quotes,
            orders,
            payments,
            notifier=notifier,
            unpaid_order_ttl_seconds=settings.unpaid_order_ttl_seconds,
        ),
        orders=orders,
        changes=OrderChanges(
            repos, orders, payments, limits=limits, notifier=notifier, tasks=tasks, emitter=emitter
        ),
        dispatch=dispatch,
        watch=watch,
        profiles=ProfileService(
            repos,
            identity=identity,
            audit=audit,
            notifier=notifier,
            support=support,
            proofs=proofs,
            payments=payments,
            blocks=blocks,
            whatsapp=whatsapp,
            idempotency=idempotency,
            emitter=emitter,
        ),
        applications=ApplicationService(repos, identity, audit, notifier, kyc=kyc, businesses=businesses),
        businesses=businesses,
        kyc=kyc,
        menu_tools=MenuToolsService(repos, catalog, file_store, settings.public_base_url),
        reviews=ReviewService(repos, orders),
        support=support,
        meal_plans=MealPlanService(repos, quotes),
        analytics=analytics,
        records=records,
        rider_records=rider_records,
        proofs=proofs,
        stock=Stock(repos, notifier),
        admin=admin,
        people=people,
        maps=maps,
        sandbox=sandbox,
    )
    register_handlers(container)
    return container


def register_handlers(c: Container) -> None:
    async def dispatch_start(payload: dict[str, Any]) -> None:
        if payload.get("fulfillment") == "delivery":
            await c.dispatch.start(str(payload["order_id"]))

    async def search_later(payload: dict[str, Any]) -> None:
        await c.dispatch.start(str(payload["order_id"]))  # which plans the search for when it is due now

    async def settle(payload: dict[str, Any]) -> None:
        order = await c.repos.orders.get(str(payload["order_id"]))
        if order is not None and order.settled_at is None:
            await c.payments.settle_completed_order(order)

    h = c.handlers
    h.on("payment.succeeded", c.orders.on_payment_succeeded)
    h.on("payment.orphaned", c.refunds.from_event)
    h.on("order.refund_pending", c.orders.on_called_off)
    h.on("order.cancelled", c.orders.on_called_off)
    # The friends of a group hear that it is called off before they hear where their money is.
    h.on("order.refund_pending", c.groups.on_refund_pending)
    h.on("order.refund_pending", c.refunds.from_event)
    h.on("order.submitted_to_restaurant", c.stock.take)
    h.on(
        "order.restaurant_accepted", c.stock.take
    )  # once per order: this is for when the first event got lost
    h.on("order.item_changed", c.changes.pay_back)
    h.on("order.refund_pending", c.stock.give_back)
    h.on("order.cancelled", c.stock.give_back)
    for step in ("succeeded", "rejected", "called_off"):
        h.on(f"refund.{step}", c.orders.on_refund_over)
    for step in ("approved", "needs_details", "failed", "succeeded", "rejected"):
        h.on(f"refund.{step}", partial(c.refunds.tell, step))
    h.on("refund.rejected", c.support.on_refund_rejected)
    # Our team decided about an order that a customer says never came: their request is answered with that.
    h.on("order.refund_pending", c.support.on_order_decided)
    h.on("order.completed", c.support.on_order_decided)
    h.on("order.paid_all_the_same", c.refunds.tell_who_is_paid)
    h.on("payment.disputed", c.watch.on_disputed)
    h.on("refund.doubled", c.watch.on_doubled_refund)
    h.on("refund.unmatched", c.watch.on_unmatched_refund)
    h.on("payment.again", c.watch.on_paid_again)
    h.on("payment.unread", c.watch.on_unread)
    h.on("plus.paid", c.membership.on_paid)
    h.on("refund.succeeded", c.membership.on_money_back)
    h.on("order.completed", c.rewards.on_order_completed)
    h.on("order.refunded", c.rewards.on_order_refunded)
    h.on("order.partially_refunded", c.rewards.on_order_refunded)
    h.on("order.charged_back", c.rewards.on_order_refunded)
    # Group orders: share payments, and refunds of paid shares when the order is called off unpaid.
    h.on("group_share.paid", c.groups.on_share_paid)
    h.on("order.cancelled", c.groups.on_order_called_off)
    h.on("order.cancelled", c.dispatch.on_order_called_off)
    h.on("order.refund_pending", c.dispatch.on_order_called_off)
    h.on("order.disputed", c.dispatch.on_order_called_off)  # staff stopped a delivery on the way
    h.on("order.disputed", c.support.on_order_disputed)  # the customer says that it never came
    # Interstate waybills: booking follow-up after payment, rider legs moving the shipment, call-offs.
    h.on("waybill.paid", c.waybills.on_paid)
    for step in ("ready_for_pickup", "rider_assigned", "picked_up"):
        h.on(f"order.{step}", c.waybills.on_leg_event)
    h.on("order.delivered", c.waybills.on_leg_event)
    h.on("order.disputed", c.waybills.on_stopped)
    h.on("order.refund_pending", c.waybills.on_called_off)
    h.on("order.cancelled", c.waybills.on_called_off)
    h.on("order.completed", c.waybills.on_completed)
    h.on("order.restaurant_accepted", dispatch_start)
    h.on("order.preparing", dispatch_start)
    h.on("order.ready_for_pickup", dispatch_start)
    h.on("order.more_time", search_later)
    h.on("order.delivered", c.dispatch.on_order_delivered)
    h.on("order.delivered", c.orders.complete_after_delivery)
    h.on("order.completed", settle)
    # What the team has to know (ADR-0040): shops that turn orders down or are late, riders who give jobs back.
    h.on("order.cancelled", c.watch.on_called_off)
    h.on("order.refund_pending", c.watch.on_called_off)
    h.on("order.completed", c.watch.on_completed)
    h.on("order.preparing", c.watch.on_rider_gone)
    h.on("order.ready_for_pickup", c.watch.on_rider_gone)
    h.on("rider.claims_order", c.watch.on_claim)
    h.on("account.deleted", c.whatsapp.forget_chats)

    r = c.task_router
    r.route(orders_mod.TASK_RESTAURANT_TIMEOUT, c.orders.restaurant_timeout)
    r.route(orders_mod.TASK_UNPAID_EXPIRY, c.orders.expire_unpaid)
    r.route(TASK_CHANGE_ANSWER, c.changes.time_is_up)
    r.route(orders_mod.TASK_PARCEL_RELEASE, c.orders.release_parcel)
    r.route(orders_mod.TASK_SCHEDULED_RELEASE, c.orders.release_scheduled)
    r.route(dispatch_mod.TASK_OFFER_TIMEOUT, c.dispatch.handle_offer_timeout)
    r.route(dispatch_mod.TASK_DISPATCH_RETRY, c.dispatch.retry)
    r.route(TASK_WATCH_ORDER, c.watch.check)
    r.route(TASK_WHATSAPP_MESSAGE, c.whatsapp.handle)
    r.route(TASK_SEND_NOTICE, c.notifier.deliver)
