import argparse
import os
from .models import TZ
from .store import Store
from .traffic import SyntheticProvider, GoogleRoutesProvider, FallbackProvider
from .telegram_bot import Bot, TelegramAPI, load_env


def provider_from_env():
    load_env()
    key = os.environ.get("GOOGLE_MAPS_API_KEY")
    syn = SyntheticProvider()
    if os.environ.get("TRAFFIC_PROVIDER", "synthetic") == "google" and key:
        return FallbackProvider(GoogleRoutesProvider(key), syn)
    return syn


def main():
    ap = argparse.ArgumentParser(prog="masar")
    ap.add_argument("cmd", choices=["demo", "bot", "web"])
    a = ap.parse_args()
    if a.cmd == "web":
        from .web import serve
        load_env()
        serve(provider_from_env(), os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8080")))
    elif a.cmd == "demo":
        from .demo import run_demo
        run_demo()
    else:
        load_env()
        bot = Bot(TelegramAPI(os.environ.get("TELEGRAM_BOT_TOKEN")), Store(os.environ.get("MASAR_DB", "masar.db")),
                  provider_from_env(), os.environ["ALLOWED_CHAT_ID"])
        bot.run()


if __name__ == "__main__":
    main()
