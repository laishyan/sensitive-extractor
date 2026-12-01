# sensitive-extractor (on-prem)

## Assignment benchmark and human review

Open `/benchmark` in the running website to inspect experiments, review the
selected 30 texts, and download the complete results and analytical report.
The dashboard keeps reviewed gold labels separate from model-generated drafts.
Precision, Recall and F1 use only reviews you explicitly mark complete.

```powershell
python -m pip install -e ".[dev,comparison,benchmark]"
python scripts/benchmark.py prepare
python scripts/benchmark.py run --key-prompt
```

The prepared corpus contains 140 contiguous public ARLIS excerpts and 60 marked
synthetic cases spanning additional topics. Texts have stable SHA-256 IDs and
source metadata. Length and complexity groups are automatic proxies, documented
in the report. Training-set overlap is unknown. The public-document collection
must be present to repeat corpus selection. The stored database is sufficient
to rerun the already selected texts.

Each experiment freezes the prompt text and hash, phrase configuration, GPT
snapshot (`gpt-4.1-mini-2025-04-14`), corpus IDs, NER source hashes, and Stanza
weight hashes. Both models are exported through the same entity schema. A changed
prompt, NER code, or weights requires a new experiment. Completed results are
skipped during resume. Only transient provider failures receive bounded retries.
An active database lease prevents a second runner from claiming the experiment.

```powershell
python scripts/benchmark.py run --experiment-id EXPERIMENT_ID --retry-failed --key-prompt
python scripts/benchmark.py export EXPERIMENT_ID
python scripts/benchmark.py import-reviews EXPERIMENT_ID reviewed.json
python scripts/benchmark.py sql-export --output SQLServer-import.sql
```

After a crashed runner, wait for its ten-minute lease to expire or use `--recover`
only after confirming the previous process has stopped. A provider request whose
response was lost can be charged again when retried. Saved successful results
are reused. Fatal authentication, model-access or quota errors stop new calls.

Exports are written under `data/benchmarks/EXPERIMENT_ID`. They include the corpus,
manifest, two JSONL result files, individual JSON answers, per-text and per-entity
CSV comparisons, review templates, saved human reviews, confirmed human-gold
errors, and an HTML report with embedded graphs. A ZIP archive is created beside
the export directory. Regenerate exports after completing reviews.

For browser review, select a substring in the original text and add its entity
label, or load either model's entities as a draft. Correct omissions, labels and
boundaries, record your observations, enter your reviewer name, and explicitly
mark the whole text reviewed. Empty gold lists are valid for reviewed negative
texts. Save at least 30 reviews including matched entities and disagreement cases.
Drafts never count toward the review requirement or accuracy metrics.

The SQL Server launcher migrates missing benchmark records as well as legacy
single-text runs. SSMS views `dbo.benchmark_corpus` and `dbo.benchmark_results`
show the selected corpus and paired results. `sql-export` produces a repeatable
Unicode SQL import for the same database when this session cannot connect directly.

## Single-text comparison

The local website at `http://127.0.0.1:8765` now includes four columns for input,
your NER answer, the OpenAI answer, and automatically detected differences.
The original extractor page is available at `/extractor`.

```powershell
python -m pip install -e ".[comparison,dev]"
# Set OPENAI_API_KEY in the server environment to enable comparisons.
python -m sensitive_extractor --serve --open-browser
```

On Windows, double-click `START-NER-LAB.cmd` to start the website. The launcher
prompts for an OpenAI key if `OPENAI_API_KEY` is absent. The key is used for that
process and is not saved. Press Enter to start with local NER only. Keep the
launcher window open while using the site. The browser opens after the model
has finished loading. A connection-refused error means the local server is
not running yet.

Select **Run NER only** to test and save locally. To compare both models, enable
the checkbox that sends the input to OpenAI, then select **Compare both models**.
`OPENAI_MODEL` selects the API model and defaults to `gpt-4.1-mini`. OpenAI uses
the same label vocabulary and configured sensitive phrases. The server validates
returned substrings and maps repeated occurrences to exact source offsets.
The comparison implementation follows the
[OpenAI structured output guide](https://developers.openai.com/api/docs/guides/structured-outputs).
If a returned substring or occurrence cannot be aligned, its original text is
retained with an alignment warning and counted as a difference. Other entities
continue to compare, and the full result is saved for review.

SQLite is created automatically at `data/comparisons.sqlite3`. Each saved run
includes the input, both entity sets, differences, model, NER mode, prompt version,
timing, usage, and provider failure status. History shows the latest 50 runs.
A request UUID prevents repeating an API call when the same request is retried.
A run left `running` after a server interruption remains visible for review.
Submit a new run to try that input again.

To use MySQL instead, create a database with the `utf8mb4` character set and set
its connection URL before starting the server. URL-encode special characters
in the username or password.

```powershell
$env:DATABASE_URL = 'mysql://USER:PASSWORD@127.0.0.1:3306/ner_lab'
python -m sensitive_extractor --serve --open-browser
```

For an explicit SQLite location, set `DATABASE_URL` to
`sqlite:///C:/path/to/comparisons.sqlite3`. Environment variables configure the
server. `.env` files are ignored by Git and are not loaded automatically.

### SQL Server and SSMS

For your local `SQLEXPRESS` instance, the SQL Server database is `NERLab`.
In SSMS, inspect `NERLab → Tables → dbo.comparison_runs` for stored records,
or query `dbo.comparison_results` for columns containing the input, NER answer,
OpenAI answer, differences, and model.

On Windows, double-click `START-NER-LAB-SQLSERVER.cmd` to run the website with
SQL Server storage. Stop any running copy of NER Lab first. The launcher copies
missing SQLite runs before starting the website, preserving their IDs and times.
It uses Windows authentication and prompts for the OpenAI key as needed.
Keep its window open while using the site.

The project environment can be prepared with these commands.

```powershell
python -m venv --system-site-packages .venv
.\.venv\Scripts\python.exe -m pip install -e ".[sqlserver]"
```

For manual configuration, set `DATABASE_URL=mssql://`. Set
`SQLSERVER_CONNECTION_STRING` to override the default ODBC Driver 18 connection
to `.\SQLEXPRESS`, database `NERLab`, with Windows authentication. The database
must exist. The app creates its table and results view when it connects.
The default certificate trust setting is for this local development instance.

```sql
USE NERLab;
SELECT input_text, ner_answer, openai_answer, differences, difference_count
FROM dbo.comparison_results
ORDER BY created_at DESC;
```

Differences distinguish NER-only entities, OpenAI-only entities, label mismatches,
boundary mismatches, and combined label/boundary mismatches. Exact offsets and
labels count as matches, with `ORG`/`ORGANIZATION` and `MONEY`/`FINANCIAL_AMOUNT`
aliases. Agreement is the percentage of paired or unmatched rows that match.
It is undefined when both answers are empty. Human annotations are needed to
measure accuracy. OpenAI output is an independent model answer.

The extraction API at `/api/extract` continues to serve local extraction.
Comparison endpoints are `GET /api/config`, `POST /api/compare`,
`GET /api/runs`, and `GET /api/runs/<uuid>`. A comparison body contains `text`,
`request_id` (a UUID), and `use_openai` (boolean). The input limit is 10,000
characters. Keep this development server on its default localhost address.

Տեքստից պոտենցիալ **կոնֆիդենցիալ ինֆորմացիա** պարունակող բառերի և
արտահայտությունների արդյունահանում՝ ամբողջովին տեղական (on-prem), առանց
ամպային ծառայությունների։

Օրինակ՝

```
input : Ես տվի Եփրեմին 100000 դրամ
output: ['Եփրեմին', '100000']
```

Մոտեցումը ոչ թե մեկ «կախարդական» մոդել է, այլ չորս շերտի համադրություն՝

1. `stanza` NER (հայերեն)՝ անվանված էնտիտիներ;
2. `stanza` POS + lemma + տեղական անունների բառարան՝ անձնանունների
   ճանաչում/ուղղում (հայերենի NER-ը թույլ է անունների վրա);
3. regex՝ email, հեռախոս, IBAN, հաշվեհամար, ՀԾՀ/ՀՎՀՀ, ժամ, ամսաթիվ, գումար;
4. կանոնային արտահայտություններ՝ և՛ ուղիղ, և՛ lemma-ականների վրա հիմնված։

Այնուհետև համընկնող արդյունքները համադրվում են ըստ պրիորիտետի։

Օրինակ՝ `Եփրեմին` անունը stanza-ի NER-ը սխալ թեգում է որպես
`ORGANIZATION` (երբեմն՝ `MONEY`), որովհետև այն չկա մոդելի բառապաշարում։
Մեր բառարանը (`Եփրեմ` կա ցանկում), lemma-ն (`եփրեմ`) և հայերեն
անձնանունների ձևաբանական կանոնները այն դարձնում են `PERSON`։

---

## Ինչու՞ հենց այս ճարտարապետությունը

Մաքուր NER մոդելը (օր.՝ միայն `stanza`) բավարար չէ կոնֆիդենցիալ
ինֆորմացիա «ջոգելու» համար, որովհետև՝

1. NER-ը գտնում է **անվանված էնտիտիներ** (անձ, կազմակերպություն, տեղ,
   ամսաթիվ, թիվ), բայց չի հասկանում «կոնֆիդենցիալություն» հասկացությունը։
2. Հայերենի `stanza` մոդելը (`armtdp`) պատրաստված է սահմանափակ տվյալների
   վրա և հաճախ սխալվում է՝ անունները դարձնում է տեղանք (GPE), սովորական
   բառերը՝ անձ (`Բառացիորեն` → PERSON), հաշվետվության տողի անվանումները՝
   կազմակերպություն։
3. Հեռախոսը, IBAN-ը, հաշվեհամարը, ՀԾՀ-ն, էլ. փոստը NER-ը գրեթե չի
   տեսնում. դրանք վստահորեն գտնվում են regex-ով։
4. «Նախնական հաշվետվություն», «ներդիր օգտագործման», «լրացուցիչ
   համաձայնագիր» նման արտահայտությունները կոնտեքստային են և ավելի
   պարզ ու վերահսկելի է գտնել բառացի ցուցակով։

Այսինքն՝ **NER + կանոններ** միասին տալիս են ավելի բարձր recall և ավելի
կանխատեսելի արդյունք, քան մաքուր մոդելը։

---

## Տեղադրում

```powershell
python -m pip install -r requirements.txt
# թեստերի համար՝
python -m pip install pytest
```

### Մոդելների ներբեռնում (միայն առաջին անգամ)

```powershell
python -m sensitive_extractor --download
```

Սա ներբեռնում է հայերենի `tokenize`, `mwt`, `pos`, `lemma`, `ner` մոդելները
տեղական քեշ։ Դրանից հետո ամեն ինչ աշխատում է **offline**։

---

## Օգտագործում

Ուղիղ տեքստ՝

```powershell
python -m sensitive_extractor --text "Ես տվի Եփրեմին 100000 դրամ"
```

Միայն բառերի ցանկը (JSON list)՝

```powershell
python -m sensitive_extractor --text "Ես տվի Եփրեմին 100000 դրամ" --texts-only
# ["Եփրեմին", "100000"]
```

Ֆայլից + JSON + HTML՝

```powershell
python -m sensitive_extractor --file examples/sample_hy.txt `
    --json out.json --html out.html
```

stdin-ից՝

```powershell
Get-Content examples/sample_hy.txt -Raw | python -m sensitive_extractor --texts-only
```

Առանց NER-ի (արագ, միայն regex + կանոններ)՝

```powershell
python -m sensitive_extractor --text "..." --no-ner
```

Այլ լեզուներով (ստանդարտ stanza-ն աջակցում է ավելի քան 70 լեզու)՝

```powershell
python -m sensitive_extractor --download --lang ru
python -m sensitive_extractor --text "..." --lang ru
```

---

## Localhost վեբ ինտերֆեյս

```powershell
python -m sensitive_extractor --serve --open-browser
```

Բրաուզերում բացվում է `http://127.0.0.1:8765/`։ Տեղադրում ես ցանկացած
տեքստ, սեղմում «Ստուգել» (կամ `Ctrl+Enter`) և ստանում ես գունավոր
ընդգծումները՝ պիտակներով ու վստահությամբ, ինչպես նաև գտնված բառերի ցանկը։

- Մեկ պրոցես՝ մեկ անգամ բեռնված stanza pipeline-ով (արագ կրկնակի հարցումներ)։
- Ամեն ինչ տեղական է. ոչ մի տվյալ դուրս չի գնում։
- Առանց մոդելի, ակնթարթային փորձարկման համար՝
  `python -m sensitive_extractor --serve --no-ner`
- Դրոշներ՝ `--host` (default `127.0.0.1`), `--port` (default `8765`)։

Կանգնեցնելու համար՝ `Ctrl+C`։

### Արագություն

- Սերվերի գործարկման ժամանակ կատարվում է **warmup**, որպեսզի առաջին
  սեղմումը նույնպես արագ լինի (միայն մեկնարկն է տևում ~15–20 վրկ՝ մոդելի
  բեռնում)։
- Մեկ հարցումը չափված է ~**50–300 ms** (կախված տեքստի երկարությունից)։
- Նույն տեքստը կրկին ստուգելիս պատասխանը գալիս է **cache-ից**՝ ակնթարթորեն
  (նշվում է «(քեշից)»)։
- Էջում ցուցադրվում է իրական server-side ժամանակը (`elapsed_ms`)

## ARLIS-ից փաստաթղթերի հավաքում

`scripts/arlis_fetch.py`-ը կապվում է arlis.am-ի որոնման ներքին JSON API-ին և
հավաքում արդյունքները (մետատվյալ + ամբողջ տեքստ)։

```powershell
# Միայն վերնագրում համընկնող փաստաթղթերը, ամբողջ տեքստով
python scripts/arlis_fetch.py --query "անձնական տվյալներ" --scope title --download

# Ամբողջ տեքստում համընկնողները (շատ ավելի շատ արդյունք)
python scripts/arlis_fetch.py --query "անձնական տվյալներ" --scope full --download

# Արագ ստուգում՝ միայն մետատվյալները
python scripts/arlis_fetch.py --query "անձնական տվյալներ" --scope title
```

Արդյունքը գրվում է `data/arlis/<query>/`՝ `results.json`, `index.md` և
`texts/<id>.txt` (մեկ ֆայլ մեկ փաստաթղթի համար)։

### Օրենքներից քաղված բառապաշար

`data/arlis_full/անձնական_տվյալներ/texts/`-ի **1062 փաստաթղթերը** օգտագործվել
են detector-ի բառապաշարը հարստացնելու համար։ Աղբյուրը հիմնականում ՀՀ
«Անձնական տվյալների պաշտպանության մասին» օրենքի (ՀՕ-49-Ն) 3-րդ հոդվածի
սահմանումներն են, իսկ տերմինների հաճախականությունը ստուգվել է իրական
կորպուսում (`scripts/mine_terms.py`)։

- **`PERSONAL_DATA`**՝ «անձնական տվյալ», «անձնական կյանք», «տվյալների
  սուբյեկտ», «հանրամատչելի անձնական տվյալ», կապի/ընտանեկան դաշտեր,
  խոցելի խմբեր (անչափահաս, հաշմանդամ, սոցիալական ապահովություն)։
- **`SPECIAL_CATEGORY`**՝ ռասայական, ազգային/էթնիկ, քաղաքական, կրոնական/
  փիլիսոփայական, արհեստակցական, առողջական վիճակ, սեռական կյանք։
- **`BIOMETRIC`**՝ կենսաչափական, կենսաբանական, գենետիկ, ԴՆԹ, մատնահետք,
  ձայնագրություն, տեսագրություն, տեսախցիկ, դեմքի պատկեր։
- **`HEALTH`**՝ ախտորոշում, հիվանդության պատմություն, բուժում, վարակ,
  քրոնիկ, ամբուլատոր, արյան խումբ, հոգեբուժական։
- **`PROFESSIONAL_SECRET`**՝ բանկային/նոտարական/փաստաբանական/ապահովագրական/
  պետական/ծառայողական գաղտնիք, փողերի լվացում, ահաբեկչություն, հետախուզում։
- **`IDENTIFIER`**՝ անձնագիր, նույնականացման/հաշվառման համար, սոցիալական
  քարտ, վարորդական վկայական, ծննդյան/ամուսնության/մահվան վկայական։
- Ընդլայնվել են նաև `FINANCIAL` (վարկային պատմություն, կենսաթոշակ,
  աշխատավարձ, հաշվեհամար, բանկային քարտ) և `LEGAL_AUDIT` (քրեական գործ,
  դատվածություն, վարչական վարույթ) խմբերը։

Այս բառապաշարը գտնվում է `sensitive_extractor/personal_data.py`-ում։ Փոփոխելուց
հետո `conf/phrases_hy.json`-ը համաժամեցնելու համար՝

```powershell
python scripts/export_phrases.py
```

Լրացուցիչ գործիքներ՝

```powershell
# բառապաշարի հաճախականությունը ըստ փաստաթղթերի
python scripts/mine_terms.py --dir "data/arlis/անձնական_տվյալներ/texts"

# detector-ի արդյունքների ամփոփումը կորպուսի վրա
python scripts/evaluate_corpus.py --dir "data/arlis/անձնական_տվյալներ/texts"
```

## Python API

```python
from sensitive_extractor import SensitiveExtractor
from sensitive_extractor.nlp import build_pipeline

nlp = build_pipeline(lang="hy", offline=True)  # on-prem
extractor = SensitiveExtractor(nlp=nlp)

text = "Նիկոլ Փաշինյանը հանդիպել է Ֆրանսիայի նախագահին Փարիզում։"

for span in extractor.extract(text):
    print(span.text, span.label, span.confidence, span.source)

# Միայն բառերի ցանկ
print(extractor.entity_texts(text))
```

`SensitiveSpan`-ը պարունակում է `start`, `end`, `text`, `label`, `source`,
`confidence`։ `start/end`-ը character offsets են, այսինքն կարող ես ճշգրտորեն
վերականգնել դիրքը բնօրինակ տեքստում։

---

## Նախագծի կառուցվածք

```
sensitive_extractor/
  __init__.py      # հանրային API
  model.py         # SensitiveSpan
  nlp.py           # stanza pipeline-ի բեռնում + download (offline)
  rules.py         # regex կանոններ, phrases, priority, confidence
  lexicon.py       # հայկական անունների լեքսիկոն, org նշիչներ
  personal_data.py # օրենքներից քաղված անձնական տվյալների բառապաշար
  extractor.py     # NER post-processing + POS/lemma + regex + phrases + merge
  highlight.py     # HTML վիզուալիզացիա
  server.py        # localhost վեբ ինտերֆեյս (stdlib http.server)
  cli.py           # հրամանային տող
conf/phrases_hy.json   # կանոնային արտահայտություններ (խմբագրվող)
scripts/               # ARLIS fetch, բառապաշարի mining, export, evaluation
examples/sample_hy.txt
tests/test_extractor.py
tests/test_server.py
pyproject.toml         # փաթեթ + pytest + ruff կարգավորումներ
.github/workflows/ci.yml
```

### Կատեգորիաներ (labels)

| Label | Ինչ է գտնում |
|---|---|
| `PERSON` | Անձնանուններ |
| `ORGANIZATION` / `ORG` | Կազմակերպություններ |
| `GPE` / `LOC` / `FAC` | Տեղանուններ, հասցեներ |
| `EMAIL`, `PHONE`, `URL` | Կապի միջոցներ |
| `IBAN`, `BANK_ACCOUNT`, `SSN_HY`, `TAX_ID`, `IDENTIFIER` | Ֆինանսական/նույնականացման տվյալներ |
| `ADDRESS` | Հասցեներ («Աբովյան փողոց 5 տուն 3», «պողոտա 45, բն. 12») |
| Անձնական տվյալներ (օրենքներից) | `PERSONAL_DATA`, `SPECIAL_CATEGORY`, `BIOMETRIC`, `HEALTH`, `PROFESSIONAL_SECRET` |
| `FINANCIAL_AMOUNT`, `MONEY`, `CARDINAL` | Գումարներ և թվեր |
| `TIME`, `DATE` | Ժամանակ / ամսաթիվ |
| `CONFIDENTIAL_DOCUMENT`, `INTERNAL_ACCESS` | Կոնֆիդենցիալ փաստաթղթի/հասանելիության նշիչներ |
| `FINANCIAL`, `LEGAL_AUDIT` | Ֆինանսական/իրավական կոնտեքստ |
| `SOURCE_IDENTITY`, `PRESSURE_OR_THREAT` | Աղբյուրի պաշտպանություն, ճնշում/սպառնալիք |

Լրացուցիչ կանոններ՝

- Մասնագիտության/դերի հապավումները (`HR`, `IT`, `CEO`, `CTO`...) և
  «...բաժին» արտահայտությունները չեն դիտվում որպես կազմակերպություն։
- Ժամը (`18:42-ին`) և ամսաթիվը (`05.03.2024`, `2024 թվականի մարտի 5-ին`)
  տարանջատվում են նաև այն դեպքում, երբ NER-ը շփոթում է դրանք. օրինակ՝
  «թվական/ամիս» բառերով ամսաթիվը չի դառնում TIME, իսկ մերկ «Ժամը» բառը
  չի դիտվում որպես ժամանակ։
- Իրար կպած նույն պիտակի մասերը միացվում են
  (`2024 թվականի` + `մարտի 5-ին` → `2024 թվականի մարտի 5-ին`)։
- Հասցեները ճանաչվում են `ADDRESS` պիտակով և գերազանցում են NER-ի
  `PERSON`/`CARDINAL` սխալ թեգերին («Աբովյան փողոց 5» → `ADDRESS`, ոչ
  `PERSON`+`CARDINAL`)։
- Հայկական հարկային/սոցիալական համարները՝ `ՀՎՀՀ՝ 01234567` → `TAX_ID`,
  `ՀԾՀ՝ 0123456789` → `SSN_HY`։ Մերկ 8-նիշանոց թիվը այլևս չի դիտվում որպես
  հեռախոս (հեռախոսն ունի `+374…` կամ `0XX…` ձևաչափ)։

---

## Ընդլայնում

### Նոր արտահայտություններ

Խմբագրիր `conf/phrases_hy.json`-ը կամ տուր սեփական ֆայլը՝

```powershell
python -m sensitive_extractor --file doc.txt --phrases my_phrases.json
```

### Նոր regex կանոն կամ անուն

- Regex՝ `sensitive_extractor/rules.py` → `default_regex_rules()`
- Անձնանունների լեքսիկոն՝ `sensitive_extractor/lexicon.py` →
  `ARMENIAN_GIVEN_NAMES` (ավելացրու անունը այստեղ՝ օր. `Եփրեմ`)
- Պրիորիտետ/վստահություն՝ `sensitive_extractor/rules.py` →
  `DEFAULT_PRIORITY`, `NER_CONFIDENCE`
- POS-ի վրա հիմնված անհայտ անունների fallback-ը կարելի է անջատել՝
  `SensitiveExtractor(..., detect_propn_names=False)`

### Ինչպես են աշխատում lemma-ական կանոնները

`stanza`-ն ապահովում է հայերենի `pos` և `lemma` պրոցեսորները։ Տեքստի բառերը
ստանում են lemma (`հաշվետվության` → `հաշվետվություն`), և phrase rules-ը
համեմատվում է lemma-ական հաջորդականության հետ։ Դա թույլ է տալիս գտնել
արտահայտությունը նաև հոլովված տեսքով։ Regex-ը մնում է ուղիղ տեքստի վրա։

---

## Թեստեր և որակ

```powershell
python -m pip install pytest ruff
python scripts/check.py
```

Հրամանը գործարկում է Ruff-ը և pytest-ը։ Սովորական թեստերը մոդելների
ներբեռնում չեն պահանջում։ GitHub Actions-ը նույն ստուգումները գործարկում է
յուրաքանչյուր push-ի և pull request-ի ժամանակ՝ Ubuntu/Windows-ի և Python
3.10/3.12/3.13-ի վրա։

Հայերենի իրական Stanza մոդելով CLI-ն ստուգելու համար մեկ անգամ տեղադրեք
կախվածությունները և ներբեռնեք մոդելները։

```powershell
python -m pip install -e '.[dev]'
python -m sensitive_extractor --download
python scripts/check.py --with-model
```

Եթե մոդելներն արդեն տեղադրված են, բավական է վերջին հրամանը։ GitHub-ում
այս ստուգումը գործարկելու համար **Actions → CI → Run workflow** բաժնում
միացրեք `with_model` տարբերակը։

---

## Սահմանափակումներ / հաջորդ քայլեր

- `stanza`-ի հայերեն NER-ը դեռ թույլ է (անունները՝ ORG/GPE, հազվադեպ
  անունները՝ բացթողում)։ Դա փոխհատուցում ենք բառարանով, lemma/POS-ով և
  ձևաբանական կանոններով, բայց ամենաճիշտ լուծումը լրացուցիչ fine-tuning-ն է
  ձեր ոլորտի տվյալների վրա։
- Բառարանը սահմանափակ է. անհայտ անունների համար աշխատում է PROPN
  fallback-ը, որը որոշ դեպքերում կարող է տեղանքը նույնպես PERSON համարել։
  Ճշգրտությունը կրիտիկական լինելու դեպքում անջատիր
  `detect_propn_names=False`։
- Հայերենի ձևաբանությունը հարուստ է. lemma-ական համեմատությունը ծածկում է
  տարածված հոլովումները, բայց ոչ բոլորը (բացառությունները)։
- Ընթացիկ phrases-ը «ընդհանուր» են. արտադրական միջավայրում պետք է
  լցնել ձեր կազմակերպության իրական տերմիններով։
- Գաղտնիության համար խորհուրդ է տրվում ամբողջ pipeline-ը պահել
  ներքին ցանցում, `offline=True` ռեժիմով։

---

## Համեմատություն այլընտրանքների հետ

| Գործիք | Առավելություն | Թերություն |
|---|---|---|
| **stanza** (ընտրված) | Բազմալեզու, on-prem, պարզ API, պաշտոնական հայերեն փաթեթ | Հայերենի ճշգրտությունը միջին է |
| spaCy | Արագ, շատ հարմարություններ | Հայերենի պաշտոնական մոդել չկա |
| HuggingFace transformers (XLM-R, mBERT) | Բարձր ճշգրտություն՝ fine-tuning-ով | Պահանջում է fine-tuning և ավելի ծանր ռեսուրսներ |
| LLM (տեղական՝ Llama/Mistral) | Ճկուն, կոնտեքստ հասկանում է | Դանդաղ, ավելի թանկ, երբեմն անկանխատեսելի |

Եթե ճշգրտությունը կրիտիկական է, ամենաուժեղ տարբերակը՝ **stanza-ի
արդյունքները + կանոնները որպես baseline**, ապա աստիճանաբար անցում
տեղական fine-tuned տրանսֆորմեր մոդելի։
