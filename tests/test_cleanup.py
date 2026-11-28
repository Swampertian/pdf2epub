from pdf2epub.cleanup import join_split_paragraphs as join


def test_joins_sentence_split_by_page_break():
    md = "E poderia ter\n\npermanecido assim não fosse um homem."
    assert join(md) == "E poderia ter permanecido assim não fosse um homem."


def test_joins_chains_and_dialog_comma():
    md = "— Tormund,\n\no Chorão, o\n\nSeis-Peles\n\ne todos eles."
    # "Seis-Peles" starts uppercase: the chain stops there.
    assert join(md) == "— Tormund, o Chorão, o\n\nSeis-Peles e todos eles."


def test_keeps_real_paragraph_boundaries():
    for md in (
        "Fim da frase.\n\nnovo parágrafo",        # terminal punctuation
        "Ele disse:\n\nque viria",                 # colon
        "Uma frase\n\nOutra frase",               # next starts uppercase
        "Uma frase\n\n— Disse ele.",              # next is dialog
        "TRADUÇÃO DE JORGE CANDEIAS\n\n*este é para os fãs*",  # all-caps credit
        "Título\n\n## seção",                     # heading
        "Lista\n\n- item",                        # list
        "Texto\n\n![f](a.png)",                   # image
        "Texto\n\n| a | b |",                     # table
        "Texto\n\n$$\nx\n$$",                     # math block
    ):
        assert join(md) == md, md


def test_emphasis_and_hyphen():
    assert join("leu o livro *Outliers*\n\ne depois") == "leu o livro *Outliers* e depois"
    assert join("uma *frase.*\n\ne outra") == "uma *frase.*\n\ne outra"
    assert join("seja bem-\n\nvindo") == "seja bem-vindo"


def test_code_fences_untouched():
    md = "```\nprint(x)\n\nvalue\n```\n\nsegue o texto\n\ncontinua"
    assert join(md) == "```\nprint(x)\n\nvalue\n```\n\nsegue o texto continua"


def test_separators_and_edges_preserved():
    assert join("") == ""
    assert join("a.\n\n\n\nb.\n") == "a.\n\n\n\nb.\n"
    assert join("sem ponto\n \n\ncontinua") == "sem ponto continua"
