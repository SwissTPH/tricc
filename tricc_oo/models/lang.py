from polib import POEntry, POFile


class SingletonLangClass(object):
    """Process-wide singleton holding the language catalogues and the ``.po`` message list.

    The state (``languages``, ``po_file`` and the seen-message list ``entries``) is built once,
    when the instance is first made; every later ``SingletonLangClass()`` returns that instance
    unchanged.
    """

    def __new__(cls):
        if not hasattr(cls, "instance"):
            instance = super(SingletonLangClass, cls).__new__(cls)
            instance.languages = None
            instance.po_file = POFile()
            instance.entries = []
            cls.instance = instance
        return cls.instance

    def add_trad(self, code, lang):
        if self.languages is None:
            self.languages = {}
        self.languages[code] = lang

    def get_trads(self, message, force_dict=False, trad=None):
        if isinstance(message, dict):
            if force_dict:
                return message
            elif trad is not None and trad in message:
                return message[trad]
            return list(message.values())[0]
        message = message.strip()
        if message == "" and (self.languages is None or trad is not None):
            if force_dict:
                return {"default": ""}
            else:
                return ""

        if message not in self.entries:
            self.po_file.insert(0, POEntry(msgid=message))
            self.entries.append(message)

        if self.languages is None or len(self.languages) == 0:
            if force_dict:
                return {"default": message}
            else:
                return message
        elif trad is not None:
            return self.languages[trad].gettext(message) if len(message) > 0 else ""
        else:
            trads = {}
            for code, lang in self.languages.items():
                trads[code] = lang.gettext(message) if len(message) > 0 else ""
            return trads

    def get_trads_map(self, col):
        if self.languages is None:
            return {col: col}
        else:
            map = {}
            for code, lang in self.languages.items():
                map[col + "::" + code] = col + "[" + code + "]"

            return map

    def to_po_file(self, path):
        self.po_file.save(fpath=path)
