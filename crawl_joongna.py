"""
중고나라 '치이카와 인어섬' 매물 크롤러 (정적: requests + BeautifulSoup)

1단계: 검색 목록(판매중)에서 URL, 제목, 가격, 등록 시점 수집
2단계: 상세 페이지에서 본문, 매물 사진, 상품 상태, 판매자 정보 수집
3단계: 실패 건 재시도 → 파생 열과 제외 후보(check_) 표시 → 검토 파일 생성

출력 파일
- joongna_urls.csv      : 목록 수집 결과
- joongna_raw.csv       : 상세 수집 원본
- joongna.csv           : 파생 열 + check_ 표시
- review_joongna.csv    : 검토용 (remove 열에 1을 적어 제외)

이미 수집한 결과가 있으면 덮어쓰지 않도록 멈춥니다.
"""
import json
import os
import re
import time
from datetime import datetime
from urllib.parse import quote, urljoin

import pandas as pd
import requests
from bs4 import BeautifulSoup

# ===== 설정 =====
KEYWORD = "치이카와 인어섬"
SORT = ""            # 최신순 파라미터 (예: "&sort=RECENT_SORT")
TEST_N = None        # 시험용 상세 수집 개수 (예: 3). 전체 수집은 None
DELAY = 1.6          # 요청 간격 (1.5초 이상)

BASE = "https://web.joongna.com"
SEARCH_URL = f"{BASE}/search/{quote(KEYWORD)}?saleYn=SALE_Y{SORT}&page={{page}}"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                   " (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
}
URL_FILE = "joongna_urls.csv"
RAW_FILE = "joongna_raw.csv"
OUT_FILE = "joongna.csv"
REVIEW_FILE = "review_joongna.csv"

TIME_RE = re.compile(r"(\d+\s*(?:초|분|시간|일|주|달|개월|년)\s*전|방금\s*전)")
FIRST_SELLER_TEXT = "첫 안심거래를 기다리고 있어요"


# ---------- 공통 ----------
def get_soup(url):
    resp = requests.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "html.parser")


def to_days(s):
    """'3개월 전' → 90 (일 단위)"""
    m = re.search(r"(\d+)\s*(초|분|시간|일|주|달|개월|년)", str(s))
    if not m:
        return 0 if "방금" in str(s) else None
    unit = {"초": 0, "분": 0, "시간": 0, "일": 1, "주": 7, "달": 30, "개월": 30, "년": 365}
    return int(m.group(1)) * unit[m.group(2)]


def mask(text):
    """본문의 전화번호와 카톡 ID를 가림"""
    text = re.sub(r"01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}", "[전화번호]", text)
    return re.sub(r"(카톡|카카오톡|오픈채팅|kakao)\s*(?:id|아이디)?\s*[:：]?\s*[A-Za-z0-9_.\-]{3,}",
                  r"\1 [ID]", text, flags=re.I)


def find_in_json(obj, keys):
    """페이지 데이터(__NEXT_DATA__)에서 이름이 keys 중 하나인 첫 값을 찾음"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys and isinstance(v, (str, int, float)):
                return v
            r = find_in_json(v, keys)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_in_json(v, keys)
            if r is not None:
                return r
    return None


# ---------- 1단계: 목록 ----------
def collect_list():
    items, seen, page = [], set(), 1
    while True:
        soup = get_soup(SEARCH_URL.format(page=page))
        new = 0
        for a in soup.select("a[href*='/product/']"):
            url = urljoin(BASE, a.get("href", "")).split("?")[0]
            if not re.search(r"/product/\d+$", url) or url in seen:
                continue
            tokens = [t.strip() for t in a.stripped_strings if t.strip()]
            if not tokens:
                continue
            price = None
            for i, t in enumerate(tokens):
                if t == "원" and i > 0:
                    d = re.sub(r"\D", "", tokens[i - 1])
                    price = int(d) if d else None
                    break
            # 제목(첫 토큰)은 빼고, '○시간 전' 형식에 정확히 맞는 것만 등록 시점으로 인정
            post_time = next((t for t in reversed(tokens[1:]) if TIME_RE.fullmatch(t)), None)
            seen.add(url)
            items.append({"url": url, "title": tokens[0], "price": price,
                          "post_datetext": post_time})
            new += 1
        print(f"[목록 {page}페이지] 신규 {new}건 | 누적 {len(items)}건")
        if new == 0:
            break
        page += 1
        time.sleep(DELAY)

    pd.DataFrame(items).to_csv(URL_FILE, index=False, encoding="utf-8-sig")
    return items


# ---------- 2단계: 상세 ----------
def get_detail(url):
    soup = get_soup(url)
    text = soup.get_text("\n", strip=True)

    # 본문: 페이지 데이터(JSON) → 없으면 meta 설명
    body = None
    nd = soup.select_one("script#__NEXT_DATA__")
    if nd:
        try:
            body = find_in_json(json.loads(nd.string),
                                {"productDescription", "description", "content"})
        except Exception:
            body = None
    if not body:
        m = soup.select_one('meta[property="og:description"]')
        body = m.get("content") if m else ""

    # 매물 사진만 (alt가 '프로필 이미지'인 판매자 사진 제외)
    imgs = []
    for img in soup.select("img"):
        src = (img.get("src") or img.get("data-src") or "").split("?")[0]
        alt = img.get("alt") or ""
        if "img2.joongna.com/media/original" in src and "프로필" not in alt and src not in imgs:
            imgs.append(src)

    # 판매자 영역은 페이지 맨 아래 → 마지막으로 나오는 값 사용
    def last_match(pattern):
        found = re.findall(pattern, text)
        return found[-1] if found else None

    safe = last_match(r"안심결제\n([\d,]+)건")
    score = last_match(r"후기 별점\n([\d.]+)")
    review = last_match(r"안심결제 후기\n([\d,]+)건")
    lastdate = last_match(r"마지막 거래일\n([^\n]+)")
    status = re.search(r"신고해 주세요\.\n([^\n]+)", text)
    first_seller = int(FIRST_SELLER_TEXT in text)

    review_count = int(review.replace(",", "")) if review else None
    if first_seller:                 # 거래 이력이 없는 신규 판매자
        safe, review_count = "0", 0

    return {
        "item_status": status.group(1) if status else None,
        "post_text": mask(str(body)),
        "img_url": "|".join(imgs),
        "safe_pay": int(safe.replace(",", "")) if safe else None,
        # 후기가 0건이면 별점 0.0은 '낮은 별점'이 아니라 '없음'
        "review_score": float(score) if score and review_count else None,
        "review_count": review_count,
        "seller_lastdate": lastdate,
        "seller_last_days": to_days(lastdate) if lastdate else None,
        "first_seller": first_seller,
    }


def make_row(item):
    return {**item, **get_detail(item["url"]),
            "platform_type": "중고나라", "keyword": KEYWORD, "sort_type": "최신순",
            "collected_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


def collect_details(items):
    jobs = items[:TEST_N] if TEST_N else items
    rows, failed = [], []
    for i, item in enumerate(jobs, 1):
        try:
            row = make_row(item)
            rows.append(row)
            if TEST_N:
                print(row, "\n")
        except Exception as e:
            failed.append(item)
            print("실패:", item["url"], type(e).__name__)
        if i % 100 == 0 or i == len(jobs):
            pd.DataFrame(rows).to_csv(RAW_FILE, index=False, encoding="utf-8-sig")
            print(f"{i} / {len(jobs)} 성공 {len(rows)} 실패 {len(failed)}")
        time.sleep(DELAY)

    # 연결 오류 등으로 실패한 건은 한 번 더 시도
    for item in failed[:]:
        try:
            rows.append(make_row(item))
            failed.remove(item)
        except Exception as e:
            print("재시도 실패:", item["url"], type(e).__name__)
        time.sleep(DELAY)

    pd.DataFrame(rows).to_csv(RAW_FILE, index=False, encoding="utf-8-sig")
    print(f"최종 성공 {len(rows)} 실패 {len(failed)}")
    return pd.DataFrame(rows)


# ---------- 3단계: 파생 열과 제외 후보 표시 ----------
def add_flags(df):
    text = df["title"].fillna("") + " " + df["post_text"].fillna("")
    df["post_about_date"] = df["post_datetext"].apply(to_days)
    df["proxy_buy"] = text.str.contains("대리|대행").astype(int)
    df["safe_pay_mention"] = text.str.contains("안심결제|안전결제|안전 결제").astype(int)

    df["check_bundle"] = df["title"].str.contains("일괄|세트|묶음").astype(int)
    df["check_bundle_text"] = df["post_text"].fillna("").str.contains(
        "일괄판매|일괄 판매|묶음판매|묶음 판매").astype(int)
    df["check_buying"] = df["title"].str.contains("삽니다|구매|구해요|교환|나눔|구함|구합니다").astype(int)
    df["check_ticket"] = df["title"].str.contains("예매|CGV|메가박스|롯데시네마").astype(int)
    df["check_unrelated"] = (~df["title"].str.contains("치이카와|먼작귀|하치와레|우사기")).astype(int)
    df["check_price"] = df["price"].isin([0, 1234, 12345, 123456]).astype(int)

    # 티켓 경고문이 상품 상태로 잘못 들어간 경우 결측 처리
    df.loc[df["item_status"].str.contains("부정판매", na=False), "item_status"] = None
    
    return df


def main():
    if os.path.exists(OUT_FILE) and not TEST_N:
        print(f"{OUT_FILE}이 이미 있어 멈춥니다. 다시 수집하려면 기존 파일을 다른 폴더로 옮기세요.")
        return

    items = collect_list()
    df = collect_details(items)
    if TEST_N:
        return

    df = add_flags(df)
    df.to_csv(OUT_FILE, index=False, encoding="utf-8-sig")

    checks = [c for c in df.columns if c.startswith("check_")]
    print(df[checks].sum())
    print("빈 값:\n", df[["post_text", "img_url", "item_status", "safe_pay",
                         "review_count"]].isna().sum())
    print("신규 판매자:", df["first_seller"].sum())

    review = df.loc[df[checks].max(axis=1) == 1, ["title", "price", "url"] + checks].copy()
    review["remove"] = ""
    review.to_csv(REVIEW_FILE, index=False, encoding="utf-8-sig")
    print(f"검토할 글 {len(review)}건 → {REVIEW_FILE}의 remove 열에 1을 적은 뒤 apply_review() 실행")


def apply_review():
    """검토를 마친 review_joongna.csv를 반영해 joongna.csv에서 제외"""
    try:
        review = pd.read_csv(REVIEW_FILE, encoding="utf-8-sig")
    except UnicodeDecodeError:
        review = pd.read_csv(REVIEW_FILE, encoding="cp949")
    df = pd.read_csv(OUT_FILE)
    clean = df[~df["url"].isin(review.loc[review["remove"] == 1, "url"])]
    clean.to_csv(OUT_FILE, index=False, encoding="utf-8-sig")
    print("제외", len(df) - len(clean), "남음", len(clean))


if __name__ == "__main__":
    main()
