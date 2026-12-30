"""치이카와 마켓 정적 크롤링 (시리즈: 치이카와 영화)

1) 목록 페이지를 최신순으로 1페이지부터 수집 (상품이 없으면 종료)
2) 원본 저장: chiikawa_market_raw_krw.csv (100건마다 중간 저장)
3) 다른 시리즈(스카이트리) 상품 제외: chiikawa_market.csv
"""
import os
import time
from datetime import datetime
from urllib.parse import urljoin

import pandas as pd
import requests
from bs4 import BeautifulSoup

SITE = "https://chiikawamarket.jp"
BASE_URL = f"{SITE}/ko/collections/chiikawamovie"
# localization=KR: 브라우저처럼 원화 가격을 받기 위한 지역 설정
HEADERS = {"User-Agent": "Mozilla/5.0", "Cookie": "localization=KR"}
RAW_CSV = "chiikawa_market_raw_krw.csv"
CLEAN_CSV = "chiikawa_market.csv"


def parse_item(li):
    """상품 카드 1개에서 정보를 뽑는다. 필수값이 없으면 None."""
    title_el = (li.select_one("a[id^='CardLink-']")
                or li.select_one("h3.card__heading a"))
    price_el = li.select_one(".price-item--regular")
    img_el = li.select_one(".card__media img")
    if not (title_el and price_el and img_el):
        return None

    title = title_el.get_text(strip=True)
    href = title_el.get("href", "").split("?")[0]
    price_text = price_el.get_text(" ", strip=True)
    img_url = img_el.get("src", "")
    if img_url.startswith("//"):
        img_url = "https:" + img_url

    # 원화가 아니면 잘못 저장되지 않도록 중단
    if "¥" in price_text:
        raise SystemExit(f"엔화 가격이 수신됨: {price_text}")
    price = "".join(ch for ch in price_text if ch.isdigit())
    if not (title and href and price and img_url):
        return None

    return {
        "url": urljoin(SITE, href),
        "title": title,
        "price": int(price),
        "platform_type": "chiikawa_market",
        "collected_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "keyword": "치이카와 영화",
        "img_url": img_url,
    }


def save(rows, path):
    pd.DataFrame(rows).to_csv(path, index=False, encoding="utf-8-sig")


def crawl():
    rows, seen = [], set()
    page, saved = 1, 0

    while True:
        url = f"{BASE_URL}?page={page}&sort_by=created-descending"
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        items = BeautifulSoup(resp.text, "html.parser").select("li.grid__item")

        new_count = 0
        for li in items:
            row = parse_item(li)
            if row is None or row["url"] in seen:  # URL 기준 중복 제거
                continue
            seen.add(row["url"])
            rows.append(row)
            new_count += 1

            if len(rows) - saved >= 100:
                save(rows, RAW_CSV)
                saved = len(rows)
                print(f"[중간 저장] {saved}건")

        print(f"{page}페이지: 신규 {new_count}건, 누적 {len(rows)}건")
        if new_count == 0:  # 다음 상품이 없으면 종료
            break
        page += 1
        time.sleep(1.6)  # 요청 간격 1.5초 이상

    return rows


def main():
    # 이미 수집한 원본을 덮어쓰지 않도록 중단
    if os.path.exists(RAW_CSV):
        raise SystemExit(f"{RAW_CSV}가 이미 있어 수집을 중단합니다.")

    rows = crawl()
    if not rows:
        raise SystemExit("수집된 상품이 없습니다. 페이지 구조를 확인하세요.")
    save(rows, RAW_CSV)

    df = pd.DataFrame(rows)
    clean = df[~df["title"].str.contains("스카이트리")]
    clean.to_csv(CLEAN_CSV, index=False, encoding="utf-8-sig")
    print(f"원본 {len(df)}건, 정제본 {len(clean)}건 저장")


if __name__ == "__main__":
    main()
