#크롤링한 파일들의 이미지 다운로드

import os, re, sys, time, random, urllib.request, urllib.error
from pathlib import Path
import pandas as pd

BASE = Path(__file__).resolve().parent    # 이 파일이 있는 폴더
SEP = "|"            # 이미지 url 주소를 구분하는 기호
MAX_IMAGES = 3       # 매물 하나당 최대 이미지 수 = 3장으로 설정.
PAUSE = 1.5          # 요청 간격(초 단위) 
OUT_DIR = BASE / "images"   # 이미지를 저장할 폴더

# 메인 함수
def main():
    #csv 파일에 담겨있는 매물들의 이미지 주소를 읽어서, 주소를 파일형식으로 저장
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    df = pd.read_csv(BASE / "cleaned.csv", encoding="utf-8-sig").drop_duplicates("url")  # 파일 읽기(같은 매물이 두번 나오면 한 번만 저장)
    if limit:
        df = df.head(limit)
    OUT_DIR.mkdir(exist_ok=True)   # images 폴더가 없으면 새로 만듦.

    log, fail, saved = [], 0, 0  # 다운로드 기록(성공/실패)을 모아 두는 리스트,  연속 실패 횟수, 저장한 이미지 수
    for _, row in df.iterrows():
        if pd.isna(row.get("img_url")):   # 이미지 주소가 비어 있는 매물은 건너뛰기
            continue
        plat = get_platform(row["platform_type"])
        lid = get_listing_id(str(row["url"]))  # 주소에서 매물 번호만 뽑음

        srcs = [s.strip() for s in str(row["img_url"]).split(SEP) if s.strip()]
        srcs = [s for s in srcs if is_own_image(plat, lid, s)][:MAX_IMAGES]    # 이 매물 자신의 이미지만 남기고, 최대 3장까지 저장.

        # 이미지 주소를 하나씩 내려받기
        for n, src in enumerate(srcs, start=1):
            path = OUT_DIR / f"{plat}_{lid}_{n}.jpg"  # 파일 저장형식 설정
            if path.exists():                      # 이미 받은 파일은 건너뜀
                continue
            data = request_url(src)    # 이미지 파일 내용 받아옴.

            # 사진 저장에 실패한 경우
            if data is None:
                fail += 1
                log.append([row["url"], n, src, "fail"])
                if fail >= 3:                      # 연속 3회 실패하면 중단.
                    print("연속 3회 실패하여 중단합니다. 차단 여부를 확인하세요.")
                    save_log(log)  # 내려받은 이미지 파일들 기록 저장
                    return
            else:  # 저장에 성공한 경우
                fail = 0    # 실패 횟수 초기화
                path.write_bytes(data)   # 이미지 파일 저장
                saved += 1   # 저장한 이미지 수 누적계산
                log.append([row["url"], n, src, "ok"])  
            time.sleep(PAUSE + random.uniform(0, 0.5))   # 서버 과부하 방지.

    save_log(log)
    print(f"이미지 {saved}장 저장 완료 ({OUT_DIR})")

# url에 요청을 보내서 이미지 내용 돌려주기
def request_url(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as res:   #응답시간 15초로 제한 (무한정 기다림 방지)
            return res.read() if res.getcode() == 200 else None   # 응답 코드 200(정상) 일 때만 이미지 내용 돌려줌.
    except urllib.error.HTTPError as e:    # 서버가 오류 코드로 답한 경우
        if e.code in (403, 429):                   
            raise SystemExit(f"HTTP {e.code}: 접속 제한이 의심되어 중단합니다.")  # 접속 제한으로 작업 중단.
        print("HTTP 오류", e.code, url)
    except Exception as e:
        print(type(e).__name__, url)
    return None

# CSV의 플랫폼 이름을 영문으로 바꾸기 
def get_platform(p):
    p = str(p)
    return "bunjang" if "번개" in p else "joongna" if "중고" in p else "etc"

# 긴 매물 주소를 번호만 뽑아오기 
def get_listing_id(url):
    m = re.search(r"/products?/(\d+)", url)        
    return m.group(1) if m else re.sub(r"\W+", "", url)[-12:]

# 이미지 파일을 매물 번호와 대조 (맞는지 확인한다.)
def is_own_image(plat, lid, src):
    # 다른 매물의 추천 이미지는 제외하고 상품번호로 시작하는 것만 비교분석.
    if plat == "bunjang":
        return os.path.basename(src.split("?")[0]).startswith(lid + "_")
    return True

# 다운로드 기록 저장
def save_log(log):
    pd.DataFrame(log, columns=["url", "n", "img_src", "status"]).to_csv(
        BASE / "download_log.csv", index=False, encoding="utf-8-sig")  # utf 인코딩. (한글 깨짐 방지)


if __name__ == "__main__":
    main()