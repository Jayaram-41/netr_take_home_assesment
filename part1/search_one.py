"""Zepto first-page search for 3 Bengaluru localities × 10 keywords.

Session lives in _session.json (gitignored). Each locality has its own
store_id / store_ids / store_etas / CSRF+XSRF. request-signature is
recomputed per request (website recipe): SHA-256 of

    body|deviceId|method|requestId|secret|url

with those keys sorted. secret is that locality's XSRF token.

  python part1/search_one.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx

KEYWORDS = [
    "protein bar",
    "peanut butter",
    "greek yogurt",
    "cold coffee",
    "energy drink",
    "dark chocolate",
    "muesli",
    "ice cream",
    "chips",
    "paneer",
]
RAW_DUMP_KEYWORDS = ("protein bar", "paneer")

SEARCH_URL = "https://bff-gateway.zepto.com/user-search-service/api/v3/search"
SIGN_PATH = "/user-search-service/api/v3/search"
SESSION_PATH = Path(__file__).with_name("_session.json")
CSV_PATH = Path(__file__).with_name("zepto_search.csv")
RAW_DIR = Path(__file__).with_name("raw")

CSV_COLUMNS = [
    "locality",
    "keyword",
    "position",
    "product",
    "brand",
    "sponsored",
    "price",
    "in_stock",
    "units_available",
    "store_id",
    "crawled_at",
]

COMPATIBLE_COMPONENTS = (
    "EXTERNAL_COUPONS,BUNDLE,MULTI_SELLER_ENABLED,ROLLUPS,SCHEDULED_DELIVERY,"
    "HOMEPAGE_V2,NEW_ETA_BANNER,VERTICAL_FEED_PRODUCT_GRID,AUTOSUGGESTION_PAGE_ENABLED,"
    "AUTOSUGGESTION_PIP,AUTOSUGGESTION_AD_PIP,BOTTOM_NAV_FULL_ICON,COUPON_WIDGET_CART_REVAMP,"
    "DELIVERY_UPSELLING_WIDGET,MARKETPLACE_CATEGORY_GRID,NO_PLATFORM_CHECK_ENABLED_V2,"
    "SUPER_SAVER:1,SUPERSTORE_V1,PROMO_CASH:0,24X7_ENABLED_V1,TABBED_CAROUSEL_V2,HP_V4_FEED,"
    "WIDGET_BASED_ETA,PC_REVAMP_1,NO_COST_EMI_V1,PRE_SEARCH,ITEMISATION_ENABLED,ZEPTO_PASS:5,"
    "BACHAT_FOR_ALL,SAMPLING_UPSELL_CAMPAIGN,DISCOUNTED_ADDONS_ENABLED,UPSELL_COUPON_SS:0,"
    "ENABLE_FLOATING_CART_BUTTON,FASHION_REVAMP,WIDGET_RESTRUCTURE,MULTITAB_V2,NEW_ROLLUPS_ENABLED,"
    "RERANKING_QCL_RELATED_PRODUCTS,PLP_ON_SEARCH,PAAN_BANNER_WIDGETIZED,ROLLUPS_UOM,DYNAMIC_FILTERS,"
    "PHARMA_ENABLED,AUTOSUGGESTION_RECIPE_PIP,SEARCH_FILTERS_V1,QUERY_DESCRIPTION_WIDGET,"
    "MEDS_WITH_SIMILAR_SALT_WIDGET,SEARCH_RELOOK,FILTER_ATTRIBUTES,LMS_BROWSE,SEARCH_PRODUCT_GRID_V2,"
    "L3_UNDERSTANDING_LAYOUT,NEW_BILL_INFO,RE_PROMISE_ETA_ORDER_SCREEN_ENABLED,"
    "MANUALLY_APPLIED_DELIVERY_FEE_RECEIVABLE,MARKETPLACE_REPLACEMENT,CART_REDESIGN_ENABLED,"
    "SHIPMENT_WIDGETIZATION_ENABLED,GIFT_CARD,SCLP_ADD_MONEY,GIFTING_ENABLED,OFSE,"
    "SWAP_AND_SAVE_ON_CART,PRICING_CAMPAIGN_ID,TABBED_CAROUSEL_V3,CART_LMS:2,SIZE_EXCHANGE_ENABLED,"
    "SAMPLING_V3,HYBRID_CAMPAIGN,"
)


def load_session() -> dict:
    if not SESSION_PATH.exists():
        raise SystemExit(
            f"Missing {SESSION_PATH.name}. Save the cookies/headers from a working "
            "zepto.com curl into that file (see the template in this script's docstring)."
        )
    return json.loads(SESSION_PATH.read_text(encoding="utf-8"))


def compact_json(obj: dict) -> str:
    # Must match JS JSON.stringify (no spaces, insertion order kept).
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sign_body(loc: dict, device_id: str, raw_body: str, request_id: str) -> tuple[str, str]:
    """Return (request-signature, x-timezone) for this POST body."""
    parts = {
        "body": raw_body,
        "deviceId": device_id,
        "method": "post",
        "requestId": request_id,
        "secret": loc["x-xsrf-token"],
        "url": SIGN_PATH,
    }
    canonical = "|".join(str(parts[key]) for key in sorted(parts))
    signature = sha256_hex(canonical)
    return signature, sha256_hex(signature)


def build_headers(
    loc: dict,
    device_id: str,
    request_id: str,
    signature: str,
    x_timezone: str,
) -> dict[str, str]:
    session_id = loc["session_id"]
    store_id = loc["store_id"]
    return {
        "accept": "application/json, text/plain, */*",
        "accept-language": "en-IN,en-GB;q=0.9,en-US;q=0.8,en;q=0.7",
        "app_sub_platform": "WEB",
        "app_version": "18.2.11",
        "appversion": "18.2.11",
        "auth_from_cookie": "true",
        "auth_revamp_flow": "v2",
        "compatible_components": COMPATIBLE_COMPONENTS,
        "connection": "close",
        "content-type": "application/json",
        "device_id": device_id,
        "deviceid": device_id,
        "marketplace_type": "SUPER_SAVER",
        "origin": "https://www.zepto.com",
        "platform": "WEB",
        "referer": "https://www.zepto.com/",
        "request-signature": signature,
        "request_id": request_id,
        "requestid": request_id,
        "sec-ch-ua": '"Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-site",
        "session_id": session_id,
        "sessionid": session_id,
        "source": "DIRECT",
        "store_etas": loc["store_etas"],
        "store_id": store_id,
        "store_ids": loc["store_ids"],
        "store_serviceability": loc["store_serviceability"],
        "storeid": store_id,
        "tenant": "ZEPTO",
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
        ),
        "x-csrf-secret": loc["x-csrf-secret"],
        "x-timezone": x_timezone,
        "x-widget-id": loc["x-widget-id"],
        "x-without-bearer": "true",
        "x-xsrf-token": loc["x-xsrf-token"],
    }


def paise_to_rupees(value) -> float | None:
    if value is None:
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    # Zepto list prices are in paise when they are large integers.
    if n >= 100 and float(n).is_integer():
        return n / 100.0
    return n


def _looks_like_ad(node: dict, inherited: bool) -> bool:
    blob = " ".join(
        str(node.get(k) or "")
        for k in ("widgetId", "widgetName", "widgetType", "type")
    ).lower()
    if inherited or "sponsor" in blob or "ads_v2" in blob or "ads_l2" in blob:
        return True
    if node.get("type") == "PRODUCT_ITEM" and inherited:
        return True
    meta = node.get("meta") if isinstance(node.get("meta"), dict) else {}
    return bool(meta.get("is_fly_wheel_ad") or node.get("isSponsored") or node.get("sponsored"))


def walk_products(node, sponsored: bool = False):
    """Yield product dicts from the nested search layout."""
    if isinstance(node, dict):
        is_ad = _looks_like_ad(node, sponsored)
        pr = node.get("productResponse")
        if isinstance(pr, dict):
            yield pr, is_ad
        # Ad carousels use PRODUCT_ITEM.data = {product, productVariant, price}
        if "product" in node and ("productVariant" in node or "discountedSellingPrice" in node):
            yield node, is_ad
        for v in node.values():
            yield from walk_products(v, is_ad)
        return
    if isinstance(node, list):
        for item in node:
            yield from walk_products(item, sponsored)


def extract_row(product: dict, sponsored: bool, fallback_store_id: str = "") -> dict:
    inner = product.get("product") or {}
    variant = product.get("productVariant") or inner.get("productVariant") or {}
    store = product.get("storeProducts") or inner.get("storeProducts") or []
    sp = store[0] if store else product
    if not isinstance(sp, dict):
        sp = product

    name = (
        inner.get("name")
        or variant.get("name")
        or product.get("name")
        or ""
    )
    brand = inner.get("brand") or product.get("brand") or ""
    price = paise_to_rupees(
        sp.get("discountedSellingPrice")
        or sp.get("sellingPrice")
        or variant.get("discountedSellingPrice")
        or product.get("discountedSellingPrice")
    )
    oos = sp.get("outOfStock")
    if oos is None:
        oos = product.get("outOfStock")
    units = sp.get("availableQuantity")
    if units is None:
        units = product.get("availableQuantity")
    store_id = (
        sp.get("storeId")
        or product.get("storeId")
        or inner.get("storeId")
        or fallback_store_id
        or ""
    )
    return {
        "product": name,
        "brand": brand,
        "price": price,
        "sponsored": "yes" if sponsored else "no",
        "in_stock": "no" if oos else "yes",
        "units_available": units,
        "store_id": store_id,
    }


def search(
    keyword: str,
    loc: dict,
    *,
    cookies: dict,
    device_id: str,
    client: httpx.Client | None = None,
) -> tuple[list[dict], dict]:
    fallback_store_id = loc["store_id"]
    body = {
        "query": keyword,
        "pageNumber": 0,
        "mode": "SHOW_ALL_RESULTS",
        "userSessionId": loc["session_id"],
    }
    raw_body = compact_json(body)

    def _post(c: httpx.Client | None) -> httpx.Response:
        last: httpx.Response | None = None
        owned: httpx.Client | None = None
        try:
            for attempt in range(6):
                try:
                    active = c or owned
                    if active is None:
                        owned = httpx.Client(timeout=30.0, follow_redirects=True)
                        active = owned
                    request_id = str(uuid.uuid4())
                    signature, x_timezone = sign_body(loc, device_id, raw_body, request_id)
                    last = active.post(
                        SEARCH_URL,
                        headers=build_headers(loc, device_id, request_id, signature, x_timezone),
                        cookies=cookies,
                        content=raw_body.encode("utf-8"),
                    )
                except (httpx.TransportError, OSError):
                    if owned is not None:
                        owned.close()
                        owned = None
                    if attempt == 5:
                        raise
                    time.sleep(3 * (attempt + 1))
                    continue
                if last.status_code in {429, 500, 502} and attempt < 5:
                    time.sleep(3 * (attempt + 1))
                    continue
                return last
        finally:
            if owned is not None:
                owned.close()
        assert last is not None
        return last

    r = _post(client)
    r.raise_for_status()
    payload = r.json()
    rows, seen = [], set()
    for product, sponsored in walk_products(payload):
        row = extract_row(product, sponsored, fallback_store_id)
        if not row["product"]:
            continue
        key = (row["product"], row["brand"], row["sponsored"])
        if key in seen:
            continue
        seen.add(key)
        rows.append(row)
    return rows, payload


def crawl_keywords(keywords: list[str] = KEYWORDS) -> list[dict]:
    session = load_session()
    cookies = session["cookies"]
    device_id = session["device_id"]
    localities = session["localities"]
    crawled_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    RAW_DIR.mkdir(exist_ok=True)
    all_rows: list[dict] = []
    first = True

    for loc in localities:
        print(f"\n== {loc['name']}  store={loc['store_id']} ==")
        for keyword in keywords:
            if not first:
                time.sleep(1.5)
            first = False
            try:
                rows, payload = search(
                    keyword, loc, cookies=cookies, device_id=device_id
                )
            except (httpx.TransportError, OSError) as exc:
                print(f"  {keyword!r:<16}  retry after {type(exc).__name__}")
                time.sleep(8)
                rows, payload = search(
                    keyword, loc, cookies=cookies, device_id=device_id
                )
            if keyword in RAW_DUMP_KEYWORDS:
                dump_path = RAW_DIR / f"{loc['slug']}_{keyword.replace(' ', '_')}.json"
                dump_path.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                print(f"  wrote {dump_path.relative_to(Path(__file__).parent)}")
            sponsored_n = sum(1 for r in rows if r["sponsored"] == "yes")
            print(
                f"  {keyword!r:<16}  products={len(rows):3d}  "
                f"sponsored={sponsored_n:2d}  organic={len(rows) - sponsored_n:3d}"
            )
            for position, row in enumerate(rows, 1):
                all_rows.append(
                    {
                        "locality": loc["name"],
                        "keyword": keyword,
                        "position": position,
                        **row,
                        "crawled_at": crawled_at,
                    }
                )
    return all_rows


def write_csv(rows: list[dict], path: Path = CSV_PATH) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    rows = crawl_keywords()
    write_csv(rows)
    print(
        f"\nwrote {CSV_PATH.name}  rows={len(rows)}  "
        f"localities=3  keywords={len(KEYWORDS)}"
    )
    if not rows:
        return
    print(f"\n{'pos':>4}  {'kw':<16}  {'sponsored':<9}  {'price':>8}  {'brand':<22}  product")
    for row in rows[:12]:
        price = f"₹{row['price']:.0f}" if row["price"] is not None else "?"
        print(
            f"{row['position']:4d}  {row['keyword']:<16}  {row['sponsored']:<9}  "
            f"{price:>8}  {str(row['brand'])[:22]:<22}  {row['product']}"
        )


if __name__ == "__main__":
    main()
