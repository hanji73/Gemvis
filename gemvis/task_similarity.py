"""Local title comparisons. No task notes or file contents enter the encoder."""
import logging
import re
import unicodedata
from collections import OrderedDict
from threading import Lock

_PREFIX = re.compile(r"^(?:fix|feat|chore|refactor|docs|test|perf|style|build|ci)(?:\([^)]*\))?!?\s*:\s*", re.I)


def clean_title(text):
    return _PREFIX.sub("", unicodedata.normalize("NFC", text).strip()).casefold().strip()


def terms(text):
    # Keep numbers, negations, and distinguishing words. Ignore only particles.
    return [re.sub(r"(?<=[가-힣]{2})(?:을|를|은|는|으로)$", "", word)
                  for word in re.findall(r"[\w]+|[^\w\s]", text)]


class TitleVectors:
    def __init__(self, encoder):
        self.encoder = encoder
        self.cache = OrderedDict()
        self.lock = Lock()

    def get(self, titles):
        try:
            with self.lock:
                if not self.encoder.is_available():
                    return {}
                titles = list(dict.fromkeys(titles))
                missing = [title for title in titles if title not in self.cache]
                if missing:
                    self.cache.update(zip(missing, self.encoder.encode(missing), strict=True))
                result = {title: self.cache[title] for title in titles}
                while len(self.cache) > 512:
                    self.cache.popitem(last=False)
                return result
        except Exception:
            logging.getLogger(__name__).warning("Task embeddings unavailable, using text matching")
            return {}
