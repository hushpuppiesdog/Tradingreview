"""증권사·거래소 API 연동 (뼈대).

각 연동은 `fetch(since)`에서 체결 목록(Execution)만 돌려주면 된다.
매매 묶기·분류·드라이브 저장은 sync.py 가 공통으로 처리한다.
아직 구현 전인 연동은 NotImplementedError 를 내고, 동기화 화면에 '준비 중'으로 표시된다.

구현 순서 제안: 업비트(인증 단순) → 바이낸스 → 한국투자증권 → IBKR
"""
from __future__ import annotations

import os

from .base import Execution


class _ApiImporter:
    id = ""
    label = ""
    env_keys: tuple[str, ...] = ()
    asset_class = ""

    def configured(self) -> bool:
        return all(os.getenv(k) for k in self.env_keys)

    def fetch(self, since: str | None) -> list[Execution]:
        raise NotImplementedError(f"{self.label} 연동은 아직 준비 중입니다. 체결 내역 CSV 가져오기를 써 주세요.")


class UpbitImporter(_ApiImporter):
    """업비트 현물. TODO: GET /v1/orders/closed (JWT 인증) → trades 배열을 Execution 으로."""
    id, label, asset_class = "upbit", "업비트 (코인현물)", "crypto_spot"
    env_keys = ("UPBIT_ACCESS_KEY", "UPBIT_SECRET_KEY")


class BinanceSpotImporter(_ApiImporter):
    """바이낸스 현물. TODO: GET /api/v3/myTrades (HMAC 서명, 심볼별 호출)."""
    id, label, asset_class = "binance-spot", "바이낸스 현물", "crypto_spot"
    env_keys = ("BINANCE_API_KEY", "BINANCE_API_SECRET")


class BinanceFuturesImporter(_ApiImporter):
    """바이낸스 USDⓈ-M 선물. TODO: GET /fapi/v1/userTrades (HMAC 서명)."""
    id, label, asset_class = "binance-futures", "바이낸스 선물", "crypto_futures"
    env_keys = ("BINANCE_API_KEY", "BINANCE_API_SECRET")


class KisImporter(_ApiImporter):
    """한국투자증권 Open API. TODO: 국내 일별주문체결조회, 해외 주문체결내역, 해외선물 체결내역.
    국내/해외 주식은 asset_class 를 비워 두고 분류 규칙(종목코드·티커)에 맡긴다."""
    id, label = "kis", "한국투자증권 (국내·미국주식, 해외선물)"
    env_keys = ("KIS_APP_KEY", "KIS_APP_SECRET", "KIS_ACCOUNT_NO")


class IbkrImporter(_ApiImporter):
    """Interactive Brokers. TODO: Flex Query(체결 보고서) 토큰으로 XML 받아 변환. 미국주식·옵션·선물."""
    id, label = "ibkr", "Interactive Brokers (미국주식·옵션·선물)"
    env_keys = ("IBKR_FLEX_TOKEN", "IBKR_FLEX_QUERY_ID")


CONNECTORS = [UpbitImporter(), BinanceSpotImporter(), BinanceFuturesImporter(), KisImporter(), IbkrImporter()]
