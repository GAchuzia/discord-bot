import logging

from .bot import WordleBot
from .config import Config


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        config = Config.from_env()
    except ValueError as error:
        raise SystemExit(str(error)) from None
    WordleBot(config).run(config.token, log_handler=None)


if __name__ == "__main__":
    main()
