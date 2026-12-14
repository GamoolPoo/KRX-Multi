#!/usr/bin/env python3
"""
5일 누적 기준 '사모·연기금·투신·외국인' 동시 순매수 종목 추출

- 4곳 동시: 네 주체 모두 5일 누적 순매수대금 > 0
- 3곳 동시: 정확히 세 주체가 순매수 (어느 주체가 빠졌는지 표시)
- 수급강도(%) = 순매수대금 / 시가총액 * 100

사용법:
    pip install pykrx pandas
    python krx_multi_buy.py              # 최근 5거래일, docs/ 에 결과 저장
    python krx_multi_buy.py --days 3     # 기간 변경
"""
import argparse
import os
from datetime import datetime, timedelta, timezone

import pandas as pd
from pykrx import stock

INVESTORS = ["사모", "연기금", "투신", "외국인"]
MARKETS = ["KOSPI", "KOSDAQ"]
KST = timezone(timedelta(hours=9))


def trading_days(end_dt: datetime, n: int) -> list[str]:
    """end_dt 이전(포함)의 최근 n거래일을 YYYYMMDD 리스트로 반환."""
    start = (end_dt - timedelta(days=n * 3 + 10)).strftime("%Y%m%d")
    end = end_dt.strftime("%Y%m%d")
    days = stock.get_previous_business_days(fromdate=start, todate=end)
    days = [d.strftime("%Y%m%d") for d in days]
    return days[-n:]


def fetch_net_buy(fromdate: str, todate: str) -> pd.DataFrame:
    """주체별 순매수대금(원)을 종목 단위로 합쳐서 반환. index=티커."""
    cols, names = {}, {}
    for inv in INVESTORS:
        frames = []
        for mk in MARKETS:
            df = stock.get_market_net_purchases_of_equities(fromdate, todate, mk, inv)
            if df is not None and not df.empty:
                frames.append(df)
        if not frames:
            raise RuntimeError(f"{inv} 데이터가 비어 있습니다 ({fromdate}~{todate})")
        df = pd.concat(frames)
        cols[inv] = df["순매수거래대금"]
        names.update(df["종목명"].to_dict())
    out = pd.DataFrame(cols).fillna(0)
    out.insert(0, "종목명", pd.Series(names))
    return out


def fetch_market_cap(date: str) -> pd.Series:
    cap = stock.get_market_cap(date, market="ALL")
    return cap["시가총액"]


def analyze(net: pd.DataFrame, cap: pd.Series) -> pd.DataFrame:
    df = net.copy()
    df["시가총액"] = cap.reindex(df.index)
    df = df[df["시가총액"] > 0].copy()

    for inv in INVESTORS:
        df[f"{inv}_강도"] = df[inv] / df["시가총액"] * 100

    buy_mask = df[INVESTORS] > 0
    df["매수주체수"] = buy_mask.sum(axis=1)
    df["매수주체"] = buy_mask.apply(
        lambda r: "+".join(i for i in INVESTORS if r[i]), axis=1
    )
    df["빠진주체"] = buy_mask.apply(
        lambda r: "+".join(i for i in INVESTORS if not r[i]), axis=1
    )
    # 매수한 주체들의 강도 합 = 종합 강도
    df["합산강도"] = sum(
        df[f"{i}_강도"].where(buy_mask[i], 0) for i in INVESTORS
    )
    df = df[df["매수주체수"] >= 3]
    return df.sort_values(["매수주체수", "합산강도"], ascending=False)


def to_html(df4: pd.DataFrame, df3: pd.DataFrame, period: str) -> str:
    def table(df: pd.DataFrame, show_missing: bool) -> str:
        if df.empty:
            return "<p>해당 종목 없음</p>"
        head = ["종목명", "코드"] + [f"{i}(%)" for i in INVESTORS] + ["합산(%)"]
        if show_missing:
            head.append("빠진 주체")
        rows = []
        for tk, r in df.iterrows():
            tds = [r["종목명"], tk]
            for i in INVESTORS:
                v = r[f"{i}_강도"]
                cls = "buy" if r[i] > 0 else "sell"
                tds.append(f'<span class="{cls}">{v:+.3f}</span>')
            tds.append(f"<b>{r['합산강도']:.3f}</b>")
            if show_missing:
                tds.append(r["빠진주체"])
            rows.append("<tr>" + "".join(f"<td>{t}</td>" for t in tds) + "</tr>")
        return (
            "<div class='wrap'><table><thead><tr>"
            + "".join(f"<th>{h}</th>" for h in head)
            + "</tr></thead><tbody>"
            + "".join(rows)
            + "</tbody></table></div>"
        )

    now = datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>동시 순매수 종목</title>
<style>
body{{font-family:-apple-system,'Noto Sans KR',sans-serif;margin:16px;background:#fafafa;color:#222}}
h1{{font-size:20px}} h2{{font-size:16px;margin-top:28px}}
.wrap{{overflow-x:auto}} table{{border-collapse:collapse;font-size:13px;white-space:nowrap}}
th,td{{padding:6px 10px;border-bottom:1px solid #ddd;text-align:right}}
th:first-child,td:first-child,th:nth-child(2),td:nth-child(2){{text-align:left}}
.buy{{color:#d33}} .sell{{color:#27c}} .note{{color:#777;font-size:12px}}
</style></head><body>
<h1>4곳·3곳 동시 순매수 종목 <span class="note">({period} 누적)</span></h1>
<p class="note">수급강도(%) = 순매수대금 ÷ 시가총액 × 100 · 주체: {", ".join(INVESTORS)} · 갱신 {now} · KRX 기준, 참고용</p>
<h2>4곳 동시 순매수 ({len(df4)}종목)</h2>{table(df4, False)}
<h2>3곳 동시 순매수 ({len(df3)}종목)</h2>{table(df3, True)}
</body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=5, help="누적 거래일 수 (기본 5)")
    ap.add_argument("--out", default="docs", help="결과 저장 폴더")
    args = ap.parse_args()

    if not (os.environ.get("KRX_ID") and os.environ.get("KRX_PW")):
        raise SystemExit(
            "KRX_ID / KRX_PW 환경 변수가 필요합니다 (data.krx.co.kr 회원 계정).\n"
            "  Mac/Linux: export KRX_ID=아이디 KRX_PW=비밀번호\n"
            "  GitHub Actions: Settings > Secrets 에 KRX_ID, KRX_PW 등록"
        )

    now = datetime.now(KST)
    days = trading_days(now, args.days)

    # 장 마감 직후엔 당일 데이터가 아직 없을 수 있어, 비어 있으면 하루씩 뒤로 물러남
    for _ in range(3):
        try:
            net = fetch_net_buy(days[0], days[-1])
            if (net[INVESTORS].abs().sum().sum()) > 0:
                break
        except RuntimeError:
            pass
        now = datetime.strptime(days[-1], "%Y%m%d").replace(tzinfo=KST) - timedelta(days=1)
        days = trading_days(now, args.days)
    else:
        raise SystemExit("KRX 데이터를 가져오지 못했습니다.")

    cap = fetch_market_cap(days[-1])
    res = analyze(net, cap)

    df4 = res[res["매수주체수"] == 4]
    df3 = res[res["매수주체수"] == 3]
    period = f"{days[0]}~{days[-1]}"

    os.makedirs(args.out, exist_ok=True)
    keep = ["종목명", "매수주체수", "매수주체", "합산강도", "시가총액"] + INVESTORS + [
        f"{i}_강도" for i in INVESTORS
    ]
    res[keep].to_csv(os.path.join(args.out, "multi_buy.csv"), encoding="utf-8-sig")
    with open(os.path.join(args.out, "index.html"), "w", encoding="utf-8") as f:
        f.write(to_html(df4, df3, period))

    print(f"기간 {period} | 4곳 {len(df4)}종목 · 3곳 {len(df3)}종목")
    for label, d in (("4곳", df4), ("3곳", df3)):
        print(f"\n[{label} 동시 순매수 상위 10]")
        for tk, r in d.head(10).iterrows():
            extra = f" (빠짐: {r['빠진주체']})" if label == "3곳" else ""
            print(f"  {r['종목명']}({tk})  합산강도 {r['합산강도']:.3f}%{extra}")


if __name__ == "__main__":
    main()
