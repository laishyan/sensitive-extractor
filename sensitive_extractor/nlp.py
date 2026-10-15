"""stanza pipeline-ի բեռնում և մոդելների ներբեռնում։

Կարևորը՝ ամեն ինչ տեղական է (on-prem)։ Առաջին անգամ մոդելները ներբեռնելուց
հետո pipeline-ը կարող է աշխատել ամբողջովին offline (``offline=True``),
առանց ցանցի։
"""

from __future__ import annotations

DEFAULT_LANG = "hy"
# mwt-ը պարտադիր է հայերենի default փաթեթի համար. pos/lemma-ն օգտագործում ենք
# անձնանունների ճանաչման և lemma-ական կանոնների համար։
DEFAULT_PROCESSORS = "tokenize,mwt,pos,lemma,ner"


def download(
    lang: str = DEFAULT_LANG,
    processors: str = DEFAULT_PROCESSORS,
    model_dir: str | None = None,
) -> None:
    """Ներբեռնում է stanza-ի մոդելները տվյալ լեզվի համար։"""

    import stanza

    kwargs: dict = {"lang": lang, "processors": processors}
    if model_dir:
        kwargs["dir"] = model_dir
    stanza.download(**kwargs)


def build_pipeline(
    lang: str = DEFAULT_LANG,
    processors: str = DEFAULT_PROCESSORS,
    use_gpu: bool = False,
    offline: bool = True,
    model_dir: str | None = None,
    verbose: bool = False,
):
    """Կառուցում է stanza-ի pipeline։

    Parameters
    ----------
    offline:
        ``True`` դեպքում չի փորձի ցանցից թարմացնել resources.json-ը և
        մոդելները. օգտագործում է միայն արդեն ներբեռնվածները։
    model_dir:
        Մոդելների պանակը (եթե դեֆոլտից տարբեր է)։
    """

    import stanza

    kwargs: dict = {
        "lang": lang,
        "processors": processors,
        "use_gpu": use_gpu,
        "verbose": verbose,
    }

    if model_dir:
        kwargs["dir"] = model_dir

    if offline:
        # REUSE_RESOURCES-ը խնդրում է չներբեռնել/չթարմացնել, այլ օգտագործել
        # առկա ռեսուրսները։ Եթե մոդելները բացակայում են՝ դուրս կգա բացատրող
        # սխալով, որից հետո պետք է կանչել ``download()``։
        try:
            from stanza import DownloadMethod

            kwargs["download_method"] = DownloadMethod.REUSE_RESOURCES
        except Exception:  # pragma: no cover - stanza-ի հին տարբերակներ
            kwargs["download_method"] = None

    return stanza.Pipeline(**kwargs)
