#!/usr/bin/env python3
"""
Amazon 注文履歴取得スクリプト
Playwrightを使用してAmazon.co.jpから注文履歴を取得し、CSVに保存します。
"""

import csv
import re
import sys
import os
import asyncio

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')

from datetime import datetime
from playwright.async_api import async_playwright, Page


async def wait_for_login(page: Page) -> bool:
    """ユーザーがログインするまで待機"""
    print("\n" + "=" * 50)
    print("ブラウザでAmazonにログインしてください。")
    print("ログイン完了後、自動的に処理が続行されます。")
    print("=" * 50 + "\n")

    for _ in range(300):
        try:
            account_element = await page.query_selector("#nav-link-accountList-nav-line-1")
            if account_element:
                text = await account_element.inner_text()
                if "ログイン" not in text and "サインイン" not in text and text.strip():
                    print(f"ログイン確認: {text}")
                    return True
        except Exception:
            pass
        await asyncio.sleep(1)
    return False


async def extract_orders_from_list_page(page: Page) -> list:
    """一覧ページから注文情報を抽出"""
    orders = []
    order_cards = await page.query_selector_all(".order-card.js-order-card")

    for card in order_cards:
        try:
            order_date = ""
            total_amount = ""
            order_id = ""

            header = await card.query_selector(".order-header")
            if header:
                header_values = await header.query_selector_all(".a-size-base.a-color-secondary.aok-break-word")
                for val in header_values:
                    text = (await val.inner_text()).strip()
                    if re.match(r'\d{4}年\d{1,2}月\d{1,2}日', text):
                        order_date = text
                    elif '￥' in text:
                        total_amount = text

            order_id_elem = await card.query_selector(".yohtmlc-order-id span[dir='ltr']")
            if order_id_elem:
                order_id = (await order_id_elem.inner_text()).strip()

            product_items = await card.query_selector_all(".item-box")

            if product_items:
                for item in product_items:
                    title_elem = await item.query_selector(".yohtmlc-product-title a")
                    product_name = ""
                    if title_elem:
                        product_name = (await title_elem.inner_text()).strip()

                    if product_name:
                        orders.append({
                            "注文日": order_date,
                            "商品名": product_name,
                            "商品価格": "",
                            "合計金額": total_amount,
                            "注文番号": order_id,
                            "販売業者": ""
                        })
            else:
                title_elems = await card.query_selector_all(".yohtmlc-product-title a")
                if title_elems:
                    for title_elem in title_elems:
                        product_name = (await title_elem.inner_text()).strip()
                        if product_name:
                            orders.append({
                                "注文日": order_date,
                                "商品名": product_name,
                                "商品価格": "",
                                "合計金額": total_amount,
                                "注文番号": order_id,
                                "販売業者": ""
                            })
                elif order_id:
                    orders.append({
                        "注文日": order_date,
                        "商品名": "",
                        "商品価格": "",
                        "合計金額": total_amount,
                        "注文番号": order_id,
                        "販売業者": ""
                    })

        except Exception as e:
            print(f"  注文情報抽出エラー: {e}")
            continue

    return orders


async def get_order_details(page: Page, order_id: str) -> dict:
    """注文詳細ページから販売業者を取得"""
    result = {"seller": ""}

    try:
        url = f"https://www.amazon.co.jp/gp/your-account/order-details?orderID={order_id}"
        await page.goto(url, timeout=60000)
        await page.wait_for_load_state("load", timeout=60000)
        await asyncio.sleep(2)

        seller_elem = await page.query_selector("span.a-size-small.a-color-secondary:has-text('販売:')")
        if seller_elem:
            text = (await seller_elem.inner_text()).strip()
            if "販売:" in text:
                result["seller"] = text.replace("販売:", "").strip()

        if not result["seller"]:
            seller_links = await page.query_selector_all("a[href*='seller='], a[href*='merchant=']")
            for link in seller_links:
                text = (await link.inner_text()).strip()
                if text and text not in ["出品者を評価", "返品商品の発送", "注文の詳細"]:
                    result["seller"] = text
                    break

    except Exception as e:
        print(f"    詳細取得エラー: {e}")

    return result


async def main():
    if len(sys.argv) > 1:
        year = sys.argv[1]
    else:
        year = input("取得したい年を入力してください (例: 2024): ").strip()

    if not year.isdigit() or len(year) != 4:
        print("無効な年です。4桁の西暦を入力してください。")
        return

    print(f"\n{year}年の注文履歴を取得します...")

    async with async_playwright() as p:
        profile_dir = os.path.join(os.path.dirname(__file__), "chrome_profile")

        browser = await p.chromium.launch_persistent_context(
            profile_dir,
            channel="chrome",
            headless=False,
            args=['--start-maximized'],
            viewport={'width': 1280, 'height': 900},
            locale='ja-JP',
            accept_downloads=True
        )
        page = browser.pages[0] if browser.pages else await browser.new_page()

        print("Amazonにアクセスしています...")
        await page.goto("https://www.amazon.co.jp/gp/css/order-history", timeout=60000)
        await page.wait_for_load_state("load", timeout=60000)
        await asyncio.sleep(3)

        is_logged_in = False
        account_element = await page.query_selector("#nav-link-accountList-nav-line-1")
        if account_element:
            text = await account_element.inner_text()
            if "ログイン" not in text and "サインイン" not in text and text.strip():
                is_logged_in = True
                print(f"ログイン済み: {text}")

        if not is_logged_in:
            print("\nログインが必要です。ブラウザでログインしてください...")
            if not await wait_for_login(page):
                print("ログインがタイムアウトしました。")
                await browser.close()
                return
            print("ログイン完了！")

        # 注文履歴ページに移動
        print(f"\n{year}年のフィルターを適用中...")
        await page.goto("https://www.amazon.co.jp/gp/css/order-history", timeout=60000)
        await page.wait_for_load_state("load", timeout=60000)
        await asyncio.sleep(2)

        # ドロップダウンから年を選択
        dropdown = await page.query_selector("#time-filter")
        if dropdown:
            print(f"  ドロップダウンで {year}年 を選択...")
            await dropdown.select_option(f"year-{year}")
            await page.wait_for_load_state("load", timeout=60000)
            await asyncio.sleep(3)
            print(f"  フィルター適用完了")
        else:
            print("  ドロップダウンが見つかりません")

        # Step 1: 全ページから一覧情報を取得
        print("\nStep 1: 注文一覧を取得中...")
        all_orders = []
        page_num = 1

        while True:
            print(f"  ページ {page_num} を処理中...")
            orders = await extract_orders_from_list_page(page)

            if orders:
                all_orders.extend(orders)
                print(f"    → {len(orders)} 件の商品を取得 (累計: {len(all_orders)})")

            # 次のページへ
            next_btn = await page.query_selector("li.a-last:not(.a-disabled) a")
            if next_btn:
                await next_btn.click()
                await page.wait_for_load_state("load", timeout=60000)
                await asyncio.sleep(2)
                page_num += 1
            else:
                break

            if page_num > 100:
                break

        print(f"\n合計 {len(all_orders)} 件の商品を取得")

        if not all_orders:
            print("注文が見つかりませんでした。")
            await browser.close()
            return

        # Step 2: 各注文の詳細ページから販売業者を取得
        print("\nStep 2: 各注文の販売業者を取得中...")

        unique_order_ids = list(dict.fromkeys([o["注文番号"] for o in all_orders if o["注文番号"]]))
        total_orders = len(unique_order_ids)
        seller_cache = {}

        for i, order_id in enumerate(unique_order_ids, 1):
            print(f"  [{i}/{total_orders}] 注文 {order_id}")
            details = await get_order_details(page, order_id)
            seller_cache[order_id] = details["seller"]
            await asyncio.sleep(0.5)

        for order in all_orders:
            order_id = order["注文番号"]
            if order_id in seller_cache:
                order["販売業者"] = seller_cache[order_id]

        # CSVに保存
        filename = f"amazon_orders_{year}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        fieldnames = ["注文日", "商品名", "商品価格", "合計金額", "注文番号", "販売業者"]

        with open(filename, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(all_orders)

        print(f"\n{len(all_orders)} 件の注文を {filename} に保存しました。")

        await browser.close()
        print("完了しました。")


if __name__ == "__main__":
    asyncio.run(main())
