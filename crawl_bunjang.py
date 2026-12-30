"""번개장터 동적 크롤링 (검색어: 치이카와 인어섬)

1) 검색 화면에서 매물 주소 수집 ('더보기' 1회 클릭 후 스크롤)
2) 매물 상세 페이지에서 정보 수집 (100건마다 저장)
3) 파생 열 추가
4) review.csv에서 remove=1로 표시한 매물 제외 -> bunjang.csv
"""
import os
import re
import time
from datetime import datetime
from urllib.parse import quote

import pandas as pd
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

KEYWORD = "치이카와 인어섬"
# 크롬에서 '최신순'을 눌렀을 때의 주소를 붙여넣기
LATEST_URL = "https://m.bunjang.co.kr/keywords/%EC%B9%98%EC%9D%B4%EC%B9%B4%EC%99%80%20%EC%9D%B8%EC%96%B4%EC%84%AC?sort=%5B%22latest%22%5D"
CHEAP_URL = (f"https://m.bunjang.co.kr/keywords/{quote(KEYWORD)}"
             "?sort=%5B%22price_asc%22%5D")
LINK = 'a[href*="/products/"]'
PHONE = r"01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}"


def collect_urls(search_url, target):
    """검색 결과에서 매물 주소를 모은다."""
    driver = webdriver.Chrome()
    driver.get(search_url)
    time.sleep(5)
    found, clicked, no_new = [], False, 0

    while len(found) < target and no_new < 5:
        before = len(found)
        for a in driver.find_elements(By.CSS_SELECTOR, LINK):
            try:
                url = a.get_attribute("href").split("?")[0]  # 추적 파라미터 제거
                title = a.text
            except Exception:  # 화면이 바뀌며 사라진 항목
                continue
            if any(w in title for w in ["삽니다", "구해요", "교환", "나눔", "구함", "구합니다"]):
                continue
            if re.search(r"/products/\d+$", url) and url not in found:
                found.append(url)
        no_new = 0 if len(found) > before else no_new + 1
        print("누적", len(found))

        buttons = driver.find_elements(By.XPATH, "//button[contains(., '더보기')]")
        if not clicked and buttons:  # '더보기'는 한 번만 클릭
            driver.execute_script("arguments[0].click();", buttons[-1])
            clicked = True
        else:  # 이후에는 마지막 매물까지 스크롤
            items = driver.find_elements(By.CSS_SELECTOR, LINK)
            if items:
                driver.execute_script("arguments[0].scrollIntoView();", items[-1])
        time.sleep(3)

    driver.quit()
    return found[:target]


def get_detail(driver, url, sort_type):
    """상세 페이지 1건의 정보를 가져온다."""
    driver.get(url)
    WebDriverWait(driver, 15).until(
        lambda d: "배송비" in d.find_element(By.TAG_NAME, "body").text)
    time.sleep(1.5)  # 요청 간격

    text = driver.find_element(By.TAG_NAME, "body").text
    lines = [x.strip() for x in text.split("\n") if x.strip()]

    # 처음 나오는 'O원' 줄이 가격, 그 앞이 제목, 뒤가 등록 시점
    p = next(i for i, x in enumerate(lines) if re.fullmatch(r"[\d,]+원", x))
    title = lines[p - 1]
    status = lines[lines.index("상품상태") + 1] if "상품상태" in lines else None
    start = lines.index("수량") + 2 if "수량" in lines else p + 1
    end = lines.index("배송비", start)
    body = "\n".join(x for x in lines[start:end] if x != "더보기")
    trade = re.search(r"거래내역\s*([\d,]+)", text)

    product_id = url.split("/")[-1]
    images = []
    for img in driver.find_elements(By.TAG_NAME, "img"):
        src = img.get_attribute("src") or ""
        if product_id in src and "%7Bcnt%7D" not in src and src not in images:
            images.append(src)

    raw = text[text.find(title):].split("구매하기")[0]

    return {
        "url": url,
        "title": title,
        "price": int(lines[p][:-1].replace(",", "")),
        "post_datetext": lines[p + 1],
        "item_status": status,
        "post_text": re.sub(PHONE, "[전화번호]", body),
        "img_url": "|".join(images),
        "bungae_count": int(trade.group(1).replace(",", "")) if trade else None,
        "platform_type": "번개장터",
        "keyword": KEYWORD,
        "sort_type": sort_type,
        "collected_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "raw_info": re.sub(PHONE, "[전화번호]", raw),
    }


def to_days(value):
    """'3주 전' 같은 표현을 대략의 경과 일수로 바꾼다."""
    m = re.search(r"(\d+)\s*(분|시간|일|주|달|개월|년)", str(value))
    if not m:
        return None
    unit = {"분": 0, "시간": 0, "일": 1, "주": 7, "달": 30, "개월": 30, "년": 365}
    return int(m.group(1)) * unit[m.group(2)]


def add_columns(df):
    text = df["title"].fillna("") + " " + df["post_text"].fillna("")
    df["post_about_date"] = df["post_datetext"].apply(to_days)
    df["proxy_buy"] = text.str.contains("대리|대행").astype(int)
    df["safe_pay_mention"] = text.str.contains("안전결제|안전 결제|번개페이").astype(int)
    df["check_bundle"] = df["title"].str.contains("일괄|세트|묶음").astype(int)
    df["check_buying"] = df["title"].str.contains("삽니다|구매|구해요|교환|나눔|구함|구합니다").astype(int)
    df["check_unrelated"] = (~text.str.contains("인어")).astype(int)
    return df


def main():
    # 이미 수집한 데이터를 덮어쓰지 않도록 중단
    if os.path.exists("bunjang_raw.csv"):
        raise SystemExit("bunjang_raw.csv가 이미 있어 수집을 중단합니다.")
    if not LATEST_URL:
        raise SystemExit("LATEST_URL에 최신순 검색 주소를 넣어주세요.")

    latest = collect_urls(LATEST_URL, 500)
    cheap = [u for u in collect_urls(CHEAP_URL, 700) if u not in latest][:180]
    jobs = [(u, "최신순") for u in latest] + [(u, "저가순") for u in cheap]

    rows, failed = [], []
    driver = webdriver.Chrome()
    for i, (url, sort_type) in enumerate(jobs, 1):
        try:
            rows.append(get_detail(driver, url, sort_type))
        except Exception as e:
            failed.append(url)
            print("실패:", url, type(e).__name__)
        if i % 100 == 0 or i == len(jobs):
            pd.DataFrame(rows).to_csv("bunjang_raw.csv", index=False,
                                      encoding="utf-8-sig")
            print(i, "/", len(jobs), "성공", len(rows), "실패", len(failed))
    driver.quit()

    df = add_columns(pd.DataFrame(rows))
    if os.path.exists("review.csv"):
        review = pd.read_csv("review.csv", encoding="utf-8-sig")
        df = df[~df["url"].isin(review.loc[review["remove"] == 1, "url"])]
    df.to_csv("bunjang.csv", index=False, encoding="utf-8-sig")
    print("저장 완료:", len(df))


if __name__ == "__main__":
    main()
