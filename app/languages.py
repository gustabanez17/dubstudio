"""Target languages and their default speaking rate (characters per second of natural speech).

The rate turns a time slot into a character budget. It's an estimate: she can adjust it per
creator and language in the translation screen after comparing with the real ElevenLabs audio.
"""
LANGUAGES = {
    "en": ("Inglês", 15.0), "es": ("Espanhol", 15.5), "fr": ("Francês", 15.0), "de": ("Alemão", 14.5),
    "it": ("Italiano", 15.0), "pt-PT": ("Português (Portugal)", 14.5), "pl": ("Polonês", 13.5),
    "nl": ("Holandês", 14.5), "sv": ("Sueco", 14.0), "da": ("Dinamarquês", 14.0), "fi": ("Finlandês", 13.0),
    "no": ("Norueguês", 14.0), "cs": ("Tcheco", 13.5), "sk": ("Eslovaco", 13.5), "hr": ("Croata", 13.5),
    "ro": ("Romeno", 14.5), "bg": ("Búlgaro", 13.5), "el": ("Grego", 14.0), "hu": ("Húngaro", 13.5),
    "uk": ("Ucraniano", 13.5), "ru": ("Russo", 13.5), "tr": ("Turco", 14.0), "ar": ("Árabe", 12.5),
    "hi": ("Hindi", 12.5), "ta": ("Tâmil", 12.0), "id": ("Indonésio", 15.0), "ms": ("Malaio", 15.0),
    "fil": ("Filipino", 15.0), "vi": ("Vietnamita", 13.0), "th": ("Tailandês", 11.0), "ja": ("Japonês", 7.5),
    "ko": ("Coreano", 7.5), "zh": ("Chinês (Mandarim)", 5.0),
}


def names():
    return {k: v[0] for k, v in LANGUAGES.items()}


def default_cps(code):
    return LANGUAGES.get(code, ("", 14.0))[1]
