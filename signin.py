#!/usr/bin/env python3
"""
网易云音乐自动签到脚本（真实 WeAPI / EAPI 实现）

做的事：
  1. 校验 Cookie 登录态（/weapi/w/nuser/account/get）
  2. 每日签到（/weapi/point/dailyTask，type=1 网页/PC 端）
  3. 黑胶乐签打卡（/weapi/vip-center-bff/task/sign）
  4. 音乐合伙人：如果是音乐合伙人，自动完成当天的测评任务
  5. 领取已完成的云贝任务（/weapi/usertool/task/todo/query -> point/receive）
  6. 播放上报：对每日推荐歌曲上报 startplay + play（实验性，能否涨听歌量以网易服务器为准）

需要的环境变量：
  NETEASE_USER_ID  网易云用户 ID（仅用于核对登录账号）
  NETEASE_COOKIE   含 MUSIC_U 与 __csrf 的整段 Cookie
"""
import base64
import binascii
import hashlib
import json
import logging
import os
import random
import sys

import requests
from Crypto.Cipher import AES

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("ncm-signin")

BASE_URL = "https://music.163.com"
PARTNER_HOST = "https://interface.music.163.com"
CLIENTLOG_HOST = "https://clientlogusf.music.163.com"

# 每次播放上报几首歌（别太大，降低风控风险）
SCROBBLE_COUNT = 3

# weapi 加密常量（与网页版前端一致）
_MODULUS = (
    "00e0b509f6259df8642dbc35662901477df22677ec152b5ff68ace615bb7"
    "b725152b3ab17a876aea8a5aa76d2e417629ec4ee341f56135fccf695280"
    "104e0312ecbda92557c93870114af6c9d05c4f7f0c3685b7a46bee255932"
    "575cce10b424d813cfe4875d3e82047b97ddef52741d546b8e289dc6935b"
    "3ece0462db0a22b8e7"
)
_PUBKEY = "010001"
_NONCE = b"0CoJUm6Qyw8W8jud"
_IV = b"0102030405060708"
_EAPI_KEY = b"e82ckenh8dichen8"

_HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Content-Type": "application/x-www-form-urlencoded",
    "Origin": BASE_URL,
    "Referer": BASE_URL + "/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
}

# 音乐合伙人测评默认打分与标签（来源：开源项目抓包整理）
_PARTNER_SCORE = 4
_PARTNER_TAGS = "4-A-1,4-B-1,4-C-1,4-D-1"


def _aes_encrypt(text: bytes, key: bytes) -> bytes:
    pad = 16 - len(text) % 16
    text = text + bytes([pad]) * pad
    cipher = AES.new(key, AES.MODE_CBC, _IV)
    return base64.b64encode(cipher.encrypt(text))


def _rsa_encrypt(key: bytes) -> str:
    reversed_key = key[::-1]
    number = int(binascii.hexlify(reversed_key), 16)
    result = pow(number, int(_PUBKEY, 16), int(_MODULUS, 16))
    return format(result, "x").zfill(256)


def weapi_encrypt(payload: dict) -> dict:
    """把业务参数加密成 weapi 需要的 params + encSecKey。"""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    secret = "".join(random.choice("0123456789abcdef") for _ in range(16)).encode("ascii")
    params = _aes_encrypt(_aes_encrypt(data, _NONCE), secret)
    return {"params": params.decode("ascii"), "encSecKey": _rsa_encrypt(secret)}


def eapi_encrypt(path: str, payload: dict) -> dict:
    """把业务参数加密成 eapi 需要的 params（AES-ECB，十六进制大写）。"""
    text = json.dumps(payload, ensure_ascii=False)
    digest = hashlib.md5(f"nobody{text}use{path}md5forencrypt".encode("utf-8")).hexdigest()
    data = f"{path}-36cd479b6b5-{text}-36cd479b6b5-{digest}".encode("utf-8")
    pad = 16 - len(data) % 16
    encrypted = AES.new(_EAPI_KEY, AES.MODE_ECB).encrypt(data + bytes([pad]) * pad)
    return {"params": encrypted.hex().upper()}


class NetEaseClient:
    def __init__(self, cookie: str, timeout: int = 15):
        self.timeout = timeout
        self.cookie = cookie
        self.session = requests.Session()
        self.session.headers.update(_HEADERS)

        self.csrf = ""
        for item in cookie.split(";"):
            item = item.strip()
            if "=" not in item:
                continue
            name, value = item.split("=", 1)
            name = name.strip()
            value = value.strip()
            self.session.cookies.set(name, value, domain=".music.163.com", path="/")
            if name == "__csrf":
                self.csrf = value

        if not self.csrf:
            logger.warning("Cookie 里没找到 __csrf，部分接口可能失败")

    def weapi(self, path: str, payload: dict = None, host: str = BASE_URL, referer: str = None) -> dict:
        body = dict(payload or {})
        body["csrf_token"] = self.csrf
        data = weapi_encrypt(body)
        headers = {}
        if referer:
            headers["Referer"] = referer
        resp = self.session.post(host + path, data=data, headers=headers, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    def eapi(self, path: str, payload: dict, host: str = CLIENTLOG_HOST) -> dict:
        """eapi 请求：客户端日志上报接口需要 os=osx 的 Cookie 与 eapi 加密。"""
        data = eapi_encrypt(path, payload)
        cookie = self.cookie
        if "os=" in cookie:
            cookie = "; ".join(
                "os=osx" if part.strip().startswith("os=") else part for part in cookie.split(";")
            )
        else:
            cookie = cookie + "; os=osx"
        headers = {"Cookie": cookie, "Referer": "https://music.163.com/"}
        resp = self.session.post(host + path, data=data, headers=headers, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    # ---------- 业务接口 ----------

    def account(self) -> dict:
        """/weapi/w/nuser/account/get 返回 account（id/userName）和 profile（userId/nickname）。"""
        return self.weapi("/weapi/w/nuser/account/get")

    def daily_sign_in(self, sign_type: int = 1) -> dict:
        """/weapi/point/dailyTask，type 1=PC/网页端；type 0（移动端）现已返回“功能暂不支持”。"""
        return self.weapi("/weapi/point/dailyTask", {"type": sign_type})

    def vip_sign(self) -> dict:
        """黑胶乐签每日打卡。返回 code=200 且 data=true 视为成功。"""
        return self.weapi("/weapi/vip-center-bff/task/sign", {})

    def yunbei_todo(self) -> list:
        """/weapi/usertool/task/todo/query 返回待办云贝任务列表。"""
        result = self.weapi("/weapi/usertool/task/todo/query")
        return result.get("data") or []

    def yunbei_claim(self, user_task_id: int, deposit_code: int) -> dict:
        """/weapi/usertool/task/point/receive 领取已完成任务的云贝。"""
        return self.weapi(
            "/weapi/usertool/task/point/receive",
            {"userTaskId": user_task_id, "depositCode": deposit_code},
        )

    # ---------- 音乐合伙人（mp.music.163.com） ----------

    def _partner(self, path: str, payload: dict = None) -> dict:
        return self.weapi(
            path, payload, host=PARTNER_HOST, referer="https://mp.music.163.com/"
        )

    def partner_user_info(self) -> dict:
        """code=200 是音乐合伙人；code=703 表示非音乐合伙人。"""
        return self._partner("/weapi/music/partner/user/info/get")

    def partner_daily_task(self) -> dict:
        return self._partner("/weapi/music/partner/daily/task/get")

    def partner_evaluate(self, task_id, work_id, score: int, tags: str) -> dict:
        payload = {
            "taskId": str(task_id),
            "workId": str(work_id),
            "score": str(score),
            "tags": tags,
            "customTags": "[]",
            "comment": "",
            "syncYunCircle": False,
            "syncComment": True,
            "source": "mp-music-partner",
            "extraScore": "",
        }
        return self._partner("/weapi/music/partner/work/evaluate", payload)

    # ---------- 播放上报 ----------

    def daily_recommend_songs(self) -> list:
        result = self.weapi("/weapi/v1/discovery/recommend/songs", {})
        return (result.get("data") or {}).get("dailySongs") or []

    def scrobble_song(self, song_id: int, duration_ms: int) -> dict:
        """上报一首歌的 startplay + play，返回两次请求的 code。"""
        start_logs = [
            {
                "action": "startplay",
                "json": {
                    "id": song_id,
                    "type": "song",
                    "mainsite": "1",
                    "mainsiteWeb": "1",
                    "content": f"id={song_id}",
                },
            }
        ]
        play_logs = [
            {
                "action": "play",
                "json": {
                    "download": 0,
                    "end": "playend",
                    "id": song_id,
                    "sourceId": song_id,
                    "time": duration_ms,
                    "type": "song",
                    "wifi": 0,
                    "source": "list",
                    "mainsite": "1",
                    "mainsiteWeb": "1",
                    "content": f"id={song_id}",
                },
            }
        ]
        r1 = self.eapi("/api/feedback/weblog", {"logs": json.dumps(start_logs)})
        r2 = self.eapi("/api/feedback/weblog", {"logs": json.dumps(play_logs)})
        return {"startplay": r1.get("code"), "play": r2.get("code")}


def main() -> int:
    user_id = os.environ.get("NETEASE_USER_ID", "").strip()
    cookie = os.environ.get("NETEASE_COOKIE", "").strip()

    if not user_id or not cookie:
        logger.error("缺少环境变量 NETEASE_USER_ID 或 NETEASE_COOKIE")
        return 1

    client = NetEaseClient(cookie)

    # 1. 校验登录态
    try:
        info = client.account()
    except Exception as exc:  # noqa: BLE001
        logger.error("请求账号信息失败：%s", exc)
        return 1

    account = info.get("account") or {}
    profile = info.get("profile") or {}
    if not account.get("id"):
        logger.error(
            "Cookie 无效或已过期（account 为空，code=%s）。请重新登录网页版并更新 NETEASE_COOKIE。",
            info.get("code"),
        )
        return 1

    logger.info(
        "登录成功：%s（用户 ID %s）",
        profile.get("nickname") or account.get("userName"),
        account.get("id"),
    )
    if str(account.get("id")) != user_id:
        logger.warning(
            "注意：Cookie 对应账号 ID %s 与 NETEASE_USER_ID %s 不一致，以实际登录账号为准",
            account.get("id"),
            user_id,
        )

    ok = True

    # 2. 每日签到（网页/PC 端 type=1）
    try:
        result = client.daily_sign_in(1)
        code = result.get("code")
        if code == 200:
            logger.info("每日签到成功，获得 %s 积分", result.get("point"))
        elif code == -2:
            logger.info("今天已经签到过了")
        else:
            logger.error("每日签到未成功：%s", result)
            ok = False
    except Exception as exc:  # noqa: BLE001
        logger.error("每日签到请求失败：%s", exc)
        ok = False

    # 3. 黑胶乐签打卡
    try:
        result = client.vip_sign()
        if result.get("code") == 200 and result.get("data"):
            logger.info("黑胶乐签打卡成功")
        else:
            logger.warning("黑胶乐签打卡未成功：%s", result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("黑胶乐签打卡请求失败：%s", exc)

    # 4. 音乐合伙人每日测评（仅音乐合伙人账号有任务）
    try:
        pinfo = client.partner_user_info()
        if pinfo.get("code") == 200:
            task = client.partner_daily_task().get("data") or {}
            task_id = task.get("id")
            works = task.get("works") or []
            if not works:
                logger.info("音乐合伙人：今日暂无待测评歌曲")
            else:
                done = 0
                for item in works:
                    if item.get("completed"):
                        continue
                    work = item.get("work") or {}
                    res = client.partner_evaluate(
                        task_id, work.get("id"), _PARTNER_SCORE, _PARTNER_TAGS
                    )
                    if res.get("code") == 200 and (res.get("data") or {}).get("evaluateRes"):
                        done += 1
                    else:
                        logger.warning("音乐合伙人测评「%s」失败：%s", work.get("name"), res)
                logger.info("音乐合伙人：今日测评 %d/%d 首完成", done, len(works))
        elif pinfo.get("code") == 703:
            logger.info("音乐合伙人：当前账号不是音乐合伙人，跳过")
        else:
            logger.warning("音乐合伙人状态查询失败：%s", pinfo)
    except Exception as exc:  # noqa: BLE001
        logger.warning("音乐合伙人流程异常：%s", exc)

    # 5. 领取已完成的云贝任务
    try:
        todo = client.yunbei_todo()
        claimable = [
            t for t in todo
            if t.get("completed") and t.get("userTaskId") and t.get("depositCode")
        ]
        if not claimable:
            logger.info("云贝任务：暂无已完成可领取的任务")
        for task in claimable:
            try:
                res = client.yunbei_claim(task["userTaskId"], task["depositCode"])
                if res.get("code") == 200:
                    logger.info(
                        "云贝任务「%s」领取成功，+%s 云贝",
                        task.get("taskName"),
                        task.get("taskPoint"),
                    )
                else:
                    logger.warning("云贝任务「%s」领取失败：%s", task.get("taskName"), res)
            except Exception as exc:  # noqa: BLE001
                logger.warning("云贝任务「%s」领取异常：%s", task.get("taskName"), exc)
    except Exception as exc:  # noqa: BLE001
        logger.warning("查询云贝任务失败：%s", exc)

    # 6. 播放上报（实验性：接口返回成功，但是否涨听歌量取决于网易服务器）
    try:
        songs = client.daily_recommend_songs()[:SCROBBLE_COUNT]
        if not songs:
            logger.info("播放上报：今日推荐歌曲为空，跳过")
        else:
            sent = 0
            for song in songs:
                sid = song.get("id")
                duration = song.get("duration") or song.get("dt") or 180000
                if not sid:
                    continue
                try:
                    codes = client.scrobble_song(sid, duration)
                    if codes.get("startplay") == 200 and codes.get("play") == 200:
                        sent += 1
                    else:
                        logger.warning("播放上报「%s」返回异常：%s", song.get("name"), codes)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("播放上报「%s」异常：%s", song.get("name"), exc)
            logger.info("播放上报：已提交 %d/%d 首（能否涨听歌量以网易服务器为准）", sent, len(songs))
    except Exception as exc:  # noqa: BLE001
        logger.warning("播放上报流程异常：%s", exc)

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
