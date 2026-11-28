from pdf2epub.language import detect_language

SAMPLES = {
    "pt": "Não sei se ele já foi embora, mas ela disse que a casa dos avós é muito "
          "bonita e que também há uma praça pela qual você passa ao ir para as lojas.",
    "en": "The man said that it was not the first time he had been there, and they "
          "were sure that this would be what their friends have wanted for the town.",
    "es": "El hombre dijo que no era la primera vez y los niños de las casas del pueblo "
          "fueron muy felices, pero también hay quien está sin sus cosas sobre el todo.",
    "fr": "Le chat est dans la maison et il ne veut pas sortir avec nous, mais elle "
          "était sur le point de partir pour les vacances aux montagnes cette année.",
    "de": "Der Hund ist nicht mit dem Mann auf die Straße gegangen, und sie war auch "
          "nicht bei der Arbeit, aber sie wird nach dem Essen wie immer zu den Eltern gehen.",
}


def test_detects_common_languages():
    for lang, text in SAMPLES.items():
        assert detect_language(text * 3) == lang, lang


def test_unsure_on_short_or_mixed_text():
    assert detect_language("Chapter 1") is None
    assert detect_language("") is None
    assert detect_language("x = 1\nprint(x)\n" * 50) is None


def test_portuguese_list_with_many_de():
    text = ("*A última grande lição*, de Mitch Albom\n\n*Enquanto o amor não vem*, de Iyanla "
            "Vanzant\n\n*Faça o que tem de ser feito*, de Bob Nelson\n\n") * 10
    assert detect_language(text) == "pt"
