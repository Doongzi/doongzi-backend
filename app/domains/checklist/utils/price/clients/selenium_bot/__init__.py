"""Selenium 기반 브라우저 자동화 봇 모듈.

HTTP JSON API가 제공되지 않는 공공 사이트에서 데이터를 조회하기 위한
headless 브라우저 자동화 봇을 제공한다.
"""

from app.domains.checklist.utils.price.clients.selenium_bot.realtyprice_bot import (
    ApartmentPriceResult,
    RealtyPriceSeleniumBot,
)

__all__ = ["ApartmentPriceResult", "RealtyPriceSeleniumBot"]
