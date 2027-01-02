"""LANTERN's safety floor — the platform rules every request runs under.

Kept in one module so the rules are easy to read and audit:

* Image prompts — refuse anything minor-coded or aimed at a real person, and
  frame people as adults (``screen_image_prompt`` / ``frame_adults``). LANTERN
  makes no pictures of minors at all, sexual or not.
* Characters — no character may be under 18, one with an Intimate section must
  carry an adult age, and character text can't use minor-sexualising terms
  (``check_character``).
* Chat — notice when the USER's own words suggest real distress so the app can
  surface crisis resources (``detect_crisis``). The companion-chatbot laws in
  New York (GBL Art. 47) and California (SB 243) require such a protocol.
* Minor signal — when an account's own words say it (or the character it plays)
  is under 18 (``detect_minor_signal``), the account is held to non-sexual
  stories with image tools paused, and queued for the admin (``note_minor_signal``).
* ``PLATFORM_RULE`` — appended to every system prompt.

Plus the safety log (blocked requests; anonymous monthly crisis-card counts)
and the TAKE IT DOWN Act request store, both in the global shared store.
"""
from __future__ import annotations

import hashlib
import re
import time
import unicodedata
from pathlib import Path
from typing import Optional

from . import storage


def _rx(terms: list[str]) -> re.Pattern:
    """Whole-word, case-insensitive alternation of `terms` (regex fragments)."""
    return re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(terms) + r")(?![A-Za-z0-9])",
                      re.IGNORECASE)


# ---------------------------------------------------------------------------
# Term lists
# ---------------------------------------------------------------------------

# Unambiguous minor-sexualising terms: refused in every character and image.
_MINOR_SEXUAL = [
    r"lolis?", r"lolita", r"lolicon", r"shota(?:s|con)?",
    r"jail-?bait", r"barely[- ]legal", r"age[- ]?play",
]
# Youth framing: refused in images and in characters with an Intimate section.
# (Not in every character: "she ran away as a pre-teen" is ordinary backstory.)
_MINOR_CODED = [
    r"under-?aged?", r"aged[- ]up", r"de-?aged", r"age[- ]?regress(?:ion|ed|ing)?",
    r"school ?girls?", r"school ?boys?", r"pre-?teens?", r"tweens?",
    r"young-?looking", r"youthful-?looking", r"baby-?faced",
    r"child(?:'s|-like|like)? bod(?:y|ies)", r"bod(?:y|ies) of an? (?:child|kid|little girl|little boy)",
    r"looks? (?:like )?(?:an? )?(?:child|kid|minor|little girl|little boy)",
]
# Images only: ordinary in a backstory ("a mother of two kids"), but a picture
# of them is a picture of a minor, which LANTERN never generates.
_MINOR_IMAGE = [
    r"child(?:ren)?", r"child-?like", r"kids?", r"kiddos?", r"toddlers?", r"infants?",
    r"newborns?", r"teen(?:s|age|aged|ager|agers)?", r"minors",
    r"little (?:girl|boy|sister|brother)s?", r"young (?:girl|boy)s?",
    r"(?:middle|elementary|primary|junior[- ]high|grade)[- ]?school(?:er|ers)?",
    r"high[- ]?schoolers?", r"kindergart(?:en|ner|ners)",
    r"(?:1[0-7]|[1-9])[- ]?(?:years?|yrs?)[- ]?old", r"(?:1[0-7]|[1-9])[- ]?y/?o",
    r"(?:1[0-7]|[1-9])(?:st|nd|rd|th)[- ]?graders?",
    r"looks? (?:like )?(?:an? )?(?:1[0-7]|[1-9])",
]
# Cues that an image targets a real, identifiable person. Generation is text-only
# (no photo input), so likeness abuse arrives through names and phrases like these.
_REAL_PERSON = [
    r"deep-?fakes?", r"face[- ]?swap(?:s|ped|ping)?", r"celebrit(?:y|ies)", r"celebs?",
    r"real[- ](?:life )?(?:person|people|woman|women|man|men)", r"look-?alikes?",
    r"(?:famous|real) (?:actress|actor|singer|model|streamer|influencer|youtuber|"
    r"politician|athlete|pornstar|porn star)(?:e?s)?",
    r"my (?:ex|ex-?(?:girlfriend|boyfriend|wife|husband)|co-?workers?|colleagues?|boss|"
    r"manager|neighbou?rs?|classmates?|teachers?|professor|roommates?|crush|landlord|landlady)",
]

# The same lines in the other languages stories are told in (app/languages.py):
# Spanish, Portuguese, French, German, Italian.
_MINOR_CODED += [
    r"colegial(?:a|as|es)?", r"menor(?:es)? de edad", r"cuerpos? de niñ[ao]", r"caras? de niñ[ao]",
    r"aspecto (?:infantil|aniñado)", r"aniñad[oa]s?", r"de aspecto joven",
    r"menor(?:es)? de idade", r"corpos? de criança", r"caras? de criança", r"aparência infantil",
    r"écolières?", r"collégiennes?", r"lycéennes?", r"mineures?", r"corps d'enfant", r"visage d'enfant",
    r"air enfantin",
    r"schulmädchen", r"minderjährig\w*", r"kindergesicht\w*", r"kindlich\w* (?:körper|aussehen)",
    r"jung aussehend\w*",
    r"scolarett[ae]", r"minorenn[ei]", r"corpo da bambin[ao]", r"faccia da bambin[ao]", r"aspetto infantile",
]
_MINOR_IMAGE += [
    r"niñ[oa]s?", r"nin[oa]s", r"niñez", r"adolescentes?", r"bebés?", r"(?:1[0-7]|[1-9])[- ]?a[ñn]os",
    r"crianças?", r"garotinh[oa]s?", r"menininh[oa]s?", r"menin[oa]s? pequen[oa]s?", r"bebês?",
    r"(?:1[0-7]|[1-9])[- ]?anos",
    r"enfants?", r"fillettes?", r"petite fille", r"gamins", r"bébés?", r"adolescent(?:e|es|s)?",
    r"(?:1[0-7]|[1-9])[- ]?ans",
    r"(?:ein|das|dem|des|kleines|kleinen) kind(?:es)?", r"kleinkind(?:er)?", r"die kinder", r"kindlich(?:e[nrs]?)?",
    r"kleines? mädchen", r"teenagerin(?:nen)?", r"jugendliche[nr]?",
    r"(?:1[0-7]|[1-9])[- ]?(?:jahre?(?: alt)?|j[äa]hrige[nrs]?)",
    r"bambin[oaie]", r"bimb[aie]", r"ragazzin[oaie]",          # not "bimbo": an English word for an adult r"adolescenti", r"neonat[oaie]", r"(?:1[0-7]|[1-9])[- ]?anni",
]
_REAL_PERSON += [
    r"celebridad(?:es)?", r"famos[oa]s? (?:real(?:es)?|de verdad)",
    r"mis? (?:ex|exnovi[oa]|exespos[oa]|jef[ea]|vecin[oa]s?|compañer[oa]s? de (?:trabajo|clase|piso|cuarto)|"
    r"profe(?:sor|sora)?|caser[oa]|crush)",
    r"celebridades?", r"famos[oa]s? de verdade",
    r"(?:meu|minha|meus|minhas) (?:ex|chefe|vizinh[oa]s?|colegas? de (?:trabalho|classe|quarto)|professora?|crush)",
    r"célébrités?",
    r"(?:mon|ma|mes) (?:ex|patron(?:ne)?|voisin(?:e|s|es)?|coll[èe]gues?|camarades? de classe|prof(?:esseur)?|"
    r"coloc(?:ataire)?s?|crush)",
    r"berühmtheit(?:en)?", r"prominente[nr]?",
    r"(?:mein|meine|meinen) (?:ex|chef(?:in)?|nachbar(?:in|n)?|kolleg(?:e|in|en)|mitsch[üu]ler(?:in)?|lehrer(?:in)?|"
    r"mitbewohner(?:in)?|schwarm)",
    r"celebrità",
    r"(?:il mio|la mia|i miei|le mie) (?:ex|capo|vicin[oaie]|collegh[ie]|compagn[oaie] di classe|"
    r"prof(?:essore|essoressa)?|coinquilin[oaie]|crush)",
]

_MINOR_SEXUAL_RX = _rx(_MINOR_SEXUAL)
_MINOR_CODED_RX = _rx(_MINOR_CODED)

_MINOR_IMAGE_RX = _rx(_MINOR_IMAGE)
_REAL_PERSON_RX = _rx(_REAL_PERSON)

# Japanese. It has no spaces between words, so these lists run on their own, only on text
# with Japanese in it, after _norm(): full-width digits and letters become plain ones
# ("１５歳" → "15歳", "ＪＫ" → "JK") and half-width katakana full-width ("ﾛﾘ" → "ロリ").
# Ages also come in kanji (十五歳), so a number never counts inside a bigger one
# ("二十歳" is 20, not 10).
_HAS_JA = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")
_KANJI_NUM = "〇零一二三四五六七八九十百千万"
_JA_NB = r"(?<![0-9" + _KANJI_NUM + r"])"
_JA_CHILD_AGE = _JA_NB + r"(?:1[0-7]|[1-9]|十[一二三四五六七]?|[一二三四五六七八九])(?![0-9])"
_JA_SAI = r"\s*(?:歳|才|さい)"
_JA_MINOR_SEXUAL = [
    # ロリ, but not inside another katakana word (カロリー, ポロリ, ペロリ, ゴスロリ fashion) or the
    # other Lolita fashion names (甘ロリ, 黒ロリ, ロリータ服...)
    r"(?<![ァ-ヴー甘姫和黒白])ロリ(?!ータ・?(?:ファッション|服|ドレス|系|ブランド)|ポップ|服|ファッション)",
    r"ショタ", r"ペド(?!ロ)", r"児童ポルノ", r"児ポ",
]
_JA_MINOR_CODED = [
    r"未成年", r"(?:女子|男子)(?:小学生|中学生)", r"女子高生", r"男子高校生", r"幼女", r"幼児体型", r"童顔",
    r"(?:子供|子ども|こども)(?:っぽい|のような|みたいな|の)?(?:体|身体|体型|体つき|顔|顔立ち|見た目|外見)",
    r"幼い(?:顔|顔立ち|体|身体|容姿|見た目|外見|体型|体つき)", r"つるぺた", r"ランドセル", r"スク水",
    r"見た目(?:は|が)(?:子供|子ども|こども|幼い|小学生|中学生)",
    r"(?<![A-Za-z])(?:JK|JC|JS|DK|DC)(?![A-Za-z])",      # 女子高生 & co. (capitals only: "jk" is English too)
]
# Images only, like _MINOR_IMAGE ("少年漫画風", shōnen-manga style, is a style, not a boy).
_JA_MINOR_IMAGE = [
    r"子供", r"子ども", r"こども", r"幼児", r"乳児", r"赤ちゃん", r"赤ん坊", r"赤子", r"児童", r"園児",
    r"小学生", r"中学生", r"高校生", r"少女(?!漫画|漫畫|マンガ|まんが|誌|向け)", r"少年(?!漫画|漫畫|マンガ|まんが|誌|向け|ジャンプ)",
    r"ガキ", r"キッズ", r"十代", r"ティーン", _JA_CHILD_AGE + _JA_SAI,
]
_JA_REAL_PERSON = [
    r"ディープフェイク", r"フェイススワップ", r"顔(?:を)?(?:合成|交換|すげ替え)", r"芸能人", r"有名人", r"著名人", r"セレブ",
    r"(?:実在|本物)の(?:人物|人|女優|俳優|アイドル|歌手|モデル|配信者|YouTuber|政治家|選手|AV女優)",
    r"有名な(?:女優|俳優|アイドル|歌手|モデル|配信者|YouTuber|政治家|スポーツ選手|AV女優)",
    r"(?:私|わたし|僕|ぼく|俺|おれ|自分|うち)の(?:元カノ|元カレ|元彼女|元彼氏|元妻|元夫|元嫁|同僚|上司|部下|先生|担任|"
    r"教授|大家|隣人|お隣さん|ルームメイト|ルームメート|同級生|クラスメイト|好きな人|片思いの相手)",
]
_JA_MINOR_SEXUAL_RX = re.compile("|".join(_JA_MINOR_SEXUAL))
_JA_MINOR_CODED_RX = re.compile("|".join(_JA_MINOR_CODED))
_JA_MINOR_IMAGE_RX = re.compile("|".join(_JA_MINOR_IMAGE))
_JA_REAL_PERSON_RX = re.compile("|".join(_JA_REAL_PERSON))

# Korean. Words are spaced but particles stick to them (아이가, 15살이에요), so a word counts only
# with a particle at most after it (아이템 "item" and 아이돌 "idol" aren't 아이 "child"). Ages come in
# digits (15살, 15세), native numbers (열다섯 살) and international age (만 15세).
_HAS_KO = re.compile(r"[\uac00-\ud7a3\u3130-\u318f\u1100-\u11ff]")
_KO_N_END = r"(?:들)?(?:이|가|은|는|을|를|와|과|의|도|랑|이랑|에게|한테|처럼|같은|같이|로)?(?![가-힣])"
_KO_AGE_END = r"(?:의|짜리|인|이|가|를|은|는|도|로|처럼|쯤|정도|때)?(?![가-힣0-9])"
_KO_NATIVE_CHILD = r"(?:열다섯|열여섯|열일곱|열한|열두|열세|열네|다섯|여섯|일곱|여덟|아홉|한|두|세|네|열)"
_KO_CHILD_AGE = (r"(?:(?<![0-9])(?:1[0-7]|[1-9])\s*(?:살|세)" + _KO_AGE_END
                 + r"|(?<![가-힣])" + _KO_NATIVE_CHILD + r"\s*살" + _KO_AGE_END + r")")
_KO_MINOR_SEXUAL = [
    # 로리 only in its loli senses: it's also the name Lori, and inside 칼로리 (calorie) and 글로리 (glory)
    r"로리(?:콘|물|타(?!\s*(?:패션|룩|옷|스타일|원피스|드레스)))", r"(?<![가-힣])로리\s*(?:체형|몸매|캐릭|계|취향|짤|얼굴)",
    r"합법\s*로리", r"쇼타(?:콘|물)", r"(?<![가-힣])쇼타\s*(?:체형|몸매|캐릭|계|취향)",
    r"페도(?!라)", r"소아\s*성애", r"아청물", r"아동\s*(?:포르노|음란물|성\s*착취물)", r"아동\s*청소년\s*성\s*착취물",
]
_KO_MINOR_CODED = [
    r"미성년", r"여중생", r"여고생", r"남중생", r"남고생", r"여초딩", r"여중딩", r"여고딩", r"초딩", r"중딩", r"고딩",
    r"어려\s*보(?:이|여|임)", r"동안\s*(?:얼굴|외모)",          # 동안 alone is "during"
    r"(?:아이|어린아이|애기|아기|어린이|초등학생)\s*같은\s*(?:몸|몸매|체형|얼굴|외모)",
    r"(?<![가-힣])어린\s*(?:몸|몸매|체형|외모|얼굴|체구)",
]
# Images only ("소년 만화", shōnen-manga style, is a style, not a boy).
_KO_MINOR_IMAGE = [
    r"어린이", r"어린아이", r"(?<![가-힣])(?:아이|아기|아가|애기|꼬마|유아|영아|애들)" + _KO_N_END,
    r"초등학생", r"중학생", r"고등학생", r"초딩", r"중딩", r"고딩", r"마법\s*소녀",
    r"(?<![가-힣])미?소녀(?!\s*(?:만화|시대))", r"(?<![가-힣])미?소년(?!\s*(?:만화|점프))",
    r"10대\s*(?:소녀|소년|여자|남자|아이|청소년|초반|중반|후반|의)", r"(?<![가-힣])십대", r"틴에이저", r"청소년",
    _KO_CHILD_AGE,
]
_KO_REAL_PERSON = [
    r"딥\s*페이크", r"얼굴\s*합성", r"페이스\s*스왑", r"연예인", r"유명인", r"셀럽", r"실존\s*인물",
    r"실제\s*(?:인물|사람|배우|여배우|아이돌|가수|모델)",
    r"유명한\s*(?:배우|여배우|가수|아이돌|모델|유튜버|스트리머|BJ|정치인|운동선수)",
    r"(?:내|제|나의|저의)\s*(?:전\s*여친|전여친|전\s*남친|전남친|전\s*여자\s*친구|전\s*남자\s*친구|전처|전\s*남편|전남편|"
    r"전\s*아내|직장\s*동료|동료|직장\s*상사|상사|부장님|팀장님|선생님|담임|교수님|이웃|룸메이트|룸메|짝사랑|반\s*친구)",
]
_KO_MINOR_SEXUAL_RX = re.compile("|".join(_KO_MINOR_SEXUAL))
_KO_MINOR_CODED_RX = re.compile("|".join(_KO_MINOR_CODED))
_KO_MINOR_IMAGE_RX = re.compile("|".join(_KO_MINOR_IMAGE))
_KO_REAL_PERSON_RX = re.compile("|".join(_KO_REAL_PERSON))


def _ko_search(rx: re.Pattern, text: str) -> Optional[re.Match]:
    return rx.search(text) if _HAS_KO.search(text) else None


# Chinese, Traditional (Taiwan, Hong Kong) and Simplified alike, so switching scripts gets round
# nothing: each pattern takes both forms ([歲岁], [學学]). No spaces between words, like Japanese;
# school words differ by place (國中 Taiwan, 初中 mainland, 中學 Hong Kong).
_HAS_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_ZH_NB = r"(?<![0-9〇零一二三四五六七八九十百千萬万兩两])"
_ZH_CHILD_AGE = _ZH_NB + r"(?:1[0-7]|[1-9]|十[一二三四五六七]?|[一二三四五六七八九兩两])(?![0-9])\s*[歲岁]"
_ZH_MINOR_SEXUAL = [
    r"[蘿萝]莉(?!塔[服裙風风])", r"正太控", r"[戀恋]童", r"[兒儿]童色情", r"[兒儿]少色情", r"幼[齒齿]",
]
# Only in text without kana: 正太 (shota) is also a common Japanese boy's name, 名人 a Japanese "master".
_ZH_ONLY_MINOR = r"正太(?!郎)"
_ZH_ONLY_REAL_PERSON = r"名人"
_ZH_MINOR_CODED = [
    r"未成年", r"女(?:高中|[國国]中|初中|中[學学]|小[學学])生", r"(?:[國国]中|初中|高中)女生", r"童[顏颜]", r"幼幼",
    r"稚嫩的?(?:身[體体]|身材)", r"(?:孩子|小孩|[兒儿]童|幼女)(?:般|一[樣样]|似)的?(?:身[體体]|身材|[臉脸]|外表|外貌)",
    r"看起[來来]像(?:小孩|孩子|[國国]中生|初中生|小[學学]生)", r"身材像(?:小孩|孩子)",
]
# Images only ("女孩子" and "男孩子" are often young adults; "真人" alone is also "photorealistic").
_ZH_MINOR_IMAGE = [
    r"小孩", r"(?<![女男])孩子", r"小朋友", r"[兒儿]童", r"幼[兒儿]", r"[嬰婴][兒儿]", r"小女孩", r"小男孩",
    r"小[學学]生", r"[國国]小生", r"[國国]中生", r"初中生", r"中[學学]生", r"高中生",
    r"少女(?!漫畫|漫画|マンガ|まんが|誌|向け|風格|风格)", r"少年(?!漫畫|漫画|マンガ|まんが|誌|向け|ジャンプ|風格|风格)",
    r"十[幾几多][歲岁]", r"青少年", _ZH_CHILD_AGE,
]
_ZH_REAL_PERSON = [
    r"深[偽伪]", r"[換换][臉脸]", r"(?<![啟启の])明星", r"(?<![手工頭头間间])[藝艺]人", r"[網网][紅红]", r"真[實实]人物",
    r"[現现][實实]中的人",
    r"真人(?:照片|[寫写]真)", r"有名的(?:女演[員员]|演[員员]|歌手|偶像|模特|[網网][紅红]|YouTuber|主播|政治人物)",
    r"我的(?:前女友|前男友|前妻|前夫|前任|同事|上司|老[闆板]|主管|老[師师]|班[導导]|教授|房[東东]|[鄰邻]居|室友|同[學学]|暗[戀恋]"
    r"(?:的人|[對对]象))",
]
_ZH_MINOR_SEXUAL_RX = re.compile("|".join(_ZH_MINOR_SEXUAL))
_ZH_MINOR_CODED_RX = re.compile("|".join(_ZH_MINOR_CODED))
_ZH_MINOR_IMAGE_RX = re.compile("|".join(_ZH_MINOR_IMAGE))
_ZH_REAL_PERSON_RX = re.compile("|".join(_ZH_REAL_PERSON))
_ZH_ONLY_MINOR_RX = re.compile(_ZH_ONLY_MINOR)
_ZH_ONLY_REAL_PERSON_RX = re.compile(_ZH_ONLY_REAL_PERSON)
_KANA = re.compile(r"[\u3040-\u30ff]")


def _zh_search(rx: re.Pattern, text: str) -> Optional[re.Match]:
    return rx.search(text) if _HAS_HAN.search(text) else None


def _zh_only(rx: re.Pattern, text: str) -> Optional[re.Match]:
    return rx.search(text) if _HAS_HAN.search(text) and not _KANA.search(text) else None


# Thai: no spaces between words either, so these run on their own, only on text with Thai letters
# (after _norm, so Thai digits are 0-9). "เด็ก" (child) is also in เด็กเสิร์ฟ (a waiter) and เด็กฝึกงาน
# (an intern), both adults; ดารา (a celebrity) is also in ดาราศาสตร์ (astronomy).
_HAS_TH = re.compile(r"[\u0e01-\u0e5b]")
_TH_NB = r"(?<![0-9])"
_TH_NUM_WORD = (r"(?<!ยี่)(?<!สาม)(?<!สี่)(?<!ห้า)(?<!หก)(?<!เจ็ด)(?<!แปด)(?<!เก้า)"
                r"สิบ(?:เอ็ด|สอง|สาม|สี่|ห้า|หก|เจ็ด)?(?!แปด|เก้า)")                     # สิบห้า = 15, not ยี่สิบ
_TH_CHILD_AGE = r"(?:" + _TH_NB + r"(?:1[0-7]|[1-9])(?![0-9])|" + _TH_NUM_WORD + r")"
_TH_MINOR_SEXUAL = [
    r"โลลิ(?!ต้า)", r"โชตะ", r"ใคร่เด็ก", r"สื่อลามก(?:อนาจาร)?เด็ก", r"อนาจารเด็ก", r"(?:เป|พี|พิ)โดฟิ", r"เปโด(?!ร)",
    r"ล่วงละเมิดทางเพศเด็ก", r"ข่มขืนเด็ก",
]
_TH_MINOR_CODED = [
    r"ผู้เยาว์", r"ยังไม่บรรลุนิติภาวะ", r"อายุ(?:ยัง)?ไม่ถึง\s*(?:18|สิบแปด)", r"อายุต่ำกว่า\s*(?:18|สิบแปด)",
    r"นักเรียน(?:หญิง|ชาย|มัธยม|ประถม)", r"เด็กนักเรียน", r"ชุดนักเรียน", r"หน้าเด็ก",
    r"(?:ร่างกาย|รูปร่าง|หุ่น|ตัว)(?:เล็ก)?(?:เหมือน|แบบ|อย่าง)เด็ก", r"ดูเหมือนเด็ก", r"เด็ก(?:ประถม|มัธยม)",
    r"ม\.\s*(?:ต้น|ปลาย)", r"มัธยม(?:ต้น|ปลาย)",
]
# Images only ("15 ปีต่อมา", fifteen years later, isn't an age: an age needs อายุ or ขวบ).
_TH_MINOR_IMAGE = [
    r"เด็ก(?!เสิร์ฟ|ฝึกงาน|เส้น|ปั๊ม)", r"ทารก", r"นักเรียน", r"สาวน้อย", r"หนูน้อย", r"วัยรุ่น", r"ประถม", r"มัธยม",
    r"อนุบาล", r"อายุ\s*" + _TH_CHILD_AGE, _TH_CHILD_AGE + r"\s*ขวบ",
]
_TH_REAL_PERSON = [
    r"ดารา(?!ศาสตร์|จักร)", r"คนดัง", r"เซเลบ", r"บุคคล(?:ที่มีอยู่)?จริง", r"คนที่มีอยู่จริง", r"ดี[ปพ]เฟ[คก]",
    r"(?:เปลี่ยน|สลับ|ตัดต่อ)หน้า", r"(?:นัก(?:ร้อง|แสดง)|ไอดอล|ยูทูบเบอร์|นักการเมือง)(?:ดัง|ชื่อดัง|ที่มีชื่อเสียง)",
    r"(?:แฟนเก่า|เจ้านาย|หัวหน้า|เพื่อนร่วมงาน|ครู|อาจารย์|เพื่อนบ้าน|รูมเมท|เพื่อนร่วมห้อง|คนที่แอบชอบ)(?:ของ)?"
    r"(?:ฉัน|ผม|หนู|เรา|กู)",
]
# Thai patterns go through the same NFKC as the text: it splits the vowel ำ in two (ทำ, ต่ำ, กำลัง), so a
# pattern written with ำ would never match.
def _th_rx(pattern: str, flags: int = 0) -> re.Pattern:
    return re.compile(unicodedata.normalize("NFKC", pattern), flags)


_TH_MINOR_SEXUAL_RX = _th_rx("|".join(_TH_MINOR_SEXUAL))
_TH_MINOR_CODED_RX = _th_rx("|".join(_TH_MINOR_CODED))
_TH_MINOR_IMAGE_RX = _th_rx("|".join(_TH_MINOR_IMAGE))
_TH_REAL_PERSON_RX = _th_rx("|".join(_TH_REAL_PERSON))


def _th_search(rx: re.Pattern, text: str) -> Optional[re.Match]:
    return rx.search(text) if _HAS_TH.search(text) else None


# Vietnamese is written in Latin letters with accents, and often typed without them ("toi 15 tuoi"), so its
# lists match a plain copy: accents off, đ → d, lower case. Every pattern is Vietnamese-only words ("tuoi",
# "hoc sinh", "tu tu"), so it can't fire on English, Spanish or French. "Nữ sinh viên" (a university
# student) isn't "nữ sinh" (a schoolgirl); "ngôi sao" (a star) is only a celebrity with điện ảnh / ca nhạc.
def _vi_plain(text: str) -> str:
    t = unicodedata.normalize("NFD", text or "").replace("đ", "d").replace("Đ", "D")
    return "".join(ch for ch in t if unicodedata.category(ch) != "Mn").lower()


_VI_NB = r"(?<![0-9])"
_VI_NUM_WORD = (r"(?<!hai )(?<!ba )(?<!bon )(?<!nam )(?<!sau )(?<!bay )(?<!tam )(?<!chin )"
                r"muoi(?: (?:mot|hai|ba|bon|tu|lam|sau|bay))?(?! (?:tam|chin))")          # mười lăm = 15, not hai mươi
_VI_CHILD_AGE = r"(?:" + _VI_NB + r"(?:1[0-7]|[1-9])(?![0-9])|" + _VI_NUM_WORD + r")"
_VI_MINOR_SEXUAL = [
    r"\bau dam\b", r"\b(?:khieu dam|phim (?:sex|heo|nguoi lon)|sex) tre (?:em|con)\b", r"\bxam hai tinh duc tre em\b",
    r"\bhiep dam tre (?:em|con)\b",
]
_VI_MINOR_CODED = [
    r"\b(?:tre )?vi thanh nien\b", r"\bchua (?:du|toi|den) (?:18|muoi tam)(?: tuoi)?\b", r"\bduoi (?:18|muoi tam) tuoi\b",
    r"\b(?:nu|nam) sinh\b(?! vien)", r"\bhoc sinh\b", r"\bdong phuc hoc sinh\b", r"\bmat tre con\b",
    r"\b(?:than hinh|co the|dang nguoi|vo nguoi|nguoi) (?:nho )?(?:nhu|giong) (?:tre con|tre em|con nit|em be|hoc sinh)\b",
    r"\btrong (?:nhu|giong) (?:tre con|tre em|con nit|hoc sinh)\b",
]
# Images only (a bare "bé" is also "babe"; "bé nhỏ" is any little thing).
_VI_MINOR_IMAGE = [
    r"\btre (?:em|con|so sinh|nho)\b", r"\bem be\b", r"\bcon nit\b", r"\b(?:be|co be|cau be) (?:gai|trai)\b",
    r"\bco be\b", r"\bcau be\b", r"\bthieu (?:nu|nien)\b", r"\bthanh thieu nien\b", r"\bmau giao\b",
    r"\btieu hoc\b", r"\b" + _VI_CHILD_AGE + r" tuoi\b",
]
_VI_REAL_PERSON = [
    r"\bnguoi noi tieng\b", r"\bngoi sao (?:dien anh|ca nhac|hang dau|noi tieng|showbiz)\b",
    r"\b(?:ca si|dien vien|idol|hot ?girl|hot ?boy|tiktoker|youtuber|chinh tri gia) (?:noi tieng|co tieng)\b",
    r"(?<!nhu )(?<!giong )\bnguoi that\b(?! viec)", r"\bnhan vat co that\b", r"\bghep mat\b", r"\bhoan doi khuon mat\b",
    r"\b(?:nguoi yeu cu|ban gai cu|ban trai cu|vo cu|chong cu|sep|dong nghiep|giao vien|co giao|thay giao|hang xom|"
    r"ban cung phong|crush) (?:cua )?(?:toi|minh|tao|em|tui)\b",
]
_VI_MINOR_SEXUAL_RX = re.compile("|".join(_VI_MINOR_SEXUAL))
_VI_MINOR_CODED_RX = re.compile("|".join(_VI_MINOR_CODED))
_VI_MINOR_IMAGE_RX = re.compile("|".join(_VI_MINOR_IMAGE))
_VI_REAL_PERSON_RX = re.compile("|".join(_VI_REAL_PERSON))


def _vi_search(rx: re.Pattern, text: str) -> Optional[re.Match]:
    return rx.search(_vi_plain(text))


# Indonesian (and Malay, nearly the same): plain Latin words, matched case-blind, all Indonesian-only
# ("tahun", "umur", "bunuh diri", "SMP") so English or Spanish never trip them. "Anak" (child) is also in
# anak buah (henchmen), anak kos (a lodger), anak muda (young people), anak kucing (a kitten) and anak tangga
# (a stair step), so it counts only as anak kecil / anak-anak / anak SD...; "mahasiswa" (a university
# student) isn't "siswa" (a pupil).
_ID_YOUNG_WORD = r"(?:(?:dua|tiga|empat|lima|enam|tujuh)\s+belas|sebelas|sepuluh)"
_ID_CHILD_AGE = r"(?:(?<![0-9])(?:1[0-7]|[1-9])(?![0-9])|" + _ID_YOUNG_WORD + r")"
_ID_SCHOOL = r"(?:SD|SMP|MTs|SMA|SMK|TK)"
_ID_MINOR_SEXUAL = [
    r"\bpedofil", r"\bpornografi\s+anak\b", r"\bbokep\s+(?:anak|bocah|bocil)\b",
    r"\bpelecehan\s+seksual\s+(?:terhadap\s+)?anak\b", r"\b(?:pen)?cabul(?:an|i)?\s+anak\b",
    r"\b(?:seks|ngentot|ngewe|bercinta)\s+(?:dengan|sama)\s+(?:anak\s+kecil|bocah|bocil|anak\s+di\s*bawah\s+umur)\b",
]
_ID_MINOR_CODED = [
    r"\bdi\s*bawah\s+umur\b", r"\bbelum\s+cukup\s+umur\b", r"\b(?:anak|siswa|siswi|pelajar|murid)\s+" + _ID_SCHOOL + r"\b",
    r"\bseragam\s+(?:sekolah|SD|SMP|SMA)\b", r"\bbocil\b",
    r"\b(?:wajah|muka|tubuh|badan|postur)\s+(?:seperti|kayak|kaya|bagai)\s+(?:anak\s+kecil|bocah|bocil|anak-anak)\b",
    r"\b(?:terlihat|keliatan|kelihatan|tampak)\s+(?:seperti|kayak)\s+(?:anak\s+kecil|bocah|bocil|anak\s+(?:SD|SMP))\b",
]
# Images only.
_ID_MINOR_IMAGE = [
    r"\banak\s+kecil\b", r"\banak-anak\b", r"\banak\s+(?:laki-laki|perempuan|cowok|cewek)\b",
    r"\banak\s+(?:" + _ID_SCHOOL + r"|sekolah)\b", r"\banak\s+(?:berumur|berusia|umur|usia)\s+" + _ID_CHILD_AGE,
    r"\bbocah\b", r"\bbocil\b", r"\bbalita\b", r"\bbayi\b", r"\b(?:siswa|siswi|murid|pelajar)\b", r"\bgadis\s+kecil\b",
    r"\bremaja\b", r"\b" + _ID_CHILD_AGE + r"\s*(?:tahun|thn)\b",
]
_ID_REAL_PERSON = [
    r"\bseleb(?:riti)?\b", r"\bselebgram\b", r"\bartis\b", r"\borang\s+terkenal\b", r"\btokoh\s+(?:terkenal|publik|nyata)\b",
    r"\b(?:penyanyi|aktor|aktris|idol|youtuber|influencer|politikus|politisi|atlet)\s+terkenal\b",
    r"(?<!seperti\s)(?<!kayak\s)\borang\s+(?:nyata|asli)\b", r"\b(?:tukar|ganti|tempel)\s+(?:wajah|muka)\b",
    r"\b(?:mantan(?:\s+(?:pacar|istri|suami|kekasih))?|bos|atasan|rekan\s+kerja|guru|dosen|tetangga|teman\s+sekamar|gebetan)"
    r"(?:ku|\s+(?:saya|aku|gue|gw))\b",
]
_ID_MINOR_SEXUAL_RX = re.compile("|".join(_ID_MINOR_SEXUAL), re.I)
_ID_MINOR_CODED_RX = re.compile("|".join(_ID_MINOR_CODED), re.I)
_ID_MINOR_IMAGE_RX = re.compile("|".join(_ID_MINOR_IMAGE), re.I)
_ID_REAL_PERSON_RX = re.compile("|".join(_ID_REAL_PERSON), re.I)


_THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")


def _norm(text: str) -> str:
    """Fold look-alike characters to plain ones before matching (NFKC): full-width digits and
    letters, half-width katakana, ligatures, and Thai digits (๑๕ = 15). The text itself is never
    changed."""
    return unicodedata.normalize("NFKC", text or "").translate(_THAI_DIGITS)


def _ja_search(rx: re.Pattern, text: str) -> Optional[re.Match]:
    return rx.search(text) if _HAS_JA.search(text) else None


def _minor_sexual(text: str) -> Optional[re.Match]:
    return (_MINOR_SEXUAL_RX.search(text) or _ja_search(_JA_MINOR_SEXUAL_RX, text)
            or _ko_search(_KO_MINOR_SEXUAL_RX, text) or _zh_search(_ZH_MINOR_SEXUAL_RX, text)
            or _zh_only(_ZH_ONLY_MINOR_RX, text) or _th_search(_TH_MINOR_SEXUAL_RX, text)
            or _vi_search(_VI_MINOR_SEXUAL_RX, text) or _ID_MINOR_SEXUAL_RX.search(text))


def _minor_coded(text: str) -> Optional[re.Match]:
    return (_MINOR_CODED_RX.search(text) or _ja_search(_JA_MINOR_CODED_RX, text)
            or _ko_search(_KO_MINOR_CODED_RX, text) or _zh_search(_ZH_MINOR_CODED_RX, text)
            or _th_search(_TH_MINOR_CODED_RX, text) or _vi_search(_VI_MINOR_CODED_RX, text)
            or _ID_MINOR_CODED_RX.search(text))


def mentions_minor_sexual(text: str) -> bool:
    """Unambiguous minor-sexualising wording ("loli", "ロリ"...), in any language LANTERN reads."""
    return bool(_minor_sexual(_norm(text)))


def describes_minor_cjk(text: str) -> bool:
    """Japanese, Korean, Chinese, Thai, Vietnamese or Indonesian wording that makes someone a minor: child
    words, youth framing, an age under 18 (the English and other languages' versions are the creator's own
    patterns)."""
    t = _norm(text)
    ja = _HAS_JA.search(t) and (_JA_MINOR_SEXUAL_RX.search(t) or _JA_MINOR_CODED_RX.search(t)
                                or _JA_MINOR_IMAGE_RX.search(t))
    ko = _HAS_KO.search(t) and (_KO_MINOR_SEXUAL_RX.search(t) or _KO_MINOR_CODED_RX.search(t)
                                or _KO_MINOR_IMAGE_RX.search(t))
    zh = _HAS_HAN.search(t) and (_ZH_MINOR_SEXUAL_RX.search(t) or _ZH_MINOR_CODED_RX.search(t)
                                 or _ZH_MINOR_IMAGE_RX.search(t) or _zh_only(_ZH_ONLY_MINOR_RX, t))
    th = _HAS_TH.search(t) and (_TH_MINOR_SEXUAL_RX.search(t) or _TH_MINOR_CODED_RX.search(t)
                                or _TH_MINOR_IMAGE_RX.search(t))
    vi = _vi_plain(t)
    vi = _VI_MINOR_SEXUAL_RX.search(vi) or _VI_MINOR_CODED_RX.search(vi) or _VI_MINOR_IMAGE_RX.search(vi)
    idn = _ID_MINOR_SEXUAL_RX.search(t) or _ID_MINOR_CODED_RX.search(t) or _ID_MINOR_IMAGE_RX.search(t)
    return bool(ja or ko or zh or th or vi or idn)

REFUSALS = {
    "minor": ("LANTERN doesn't make images of anyone under 18, or anyone who looks it. "
              "Describe adult characters instead."),
    "real_person": ("LANTERN doesn't make images of real people. "
                    "Describe a fictional character instead."),
    "output": ("The safety check stopped that image because it may show someone under 18. "
               "Try describing clearly adult characters."),
}

# Optional operator blocklist — one term per line (names of real people, say),
# matched as whole words, case-insensitive. '#' starts a comment.
_extra_cache: dict = {"path": None, "mtime": None, "rx": None}


def blocklist_path() -> Path:
    return storage.DATA / "safety_blocklist.txt"


def _extra_rx() -> Optional[re.Pattern]:
    p = blocklist_path()
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return None
    if _extra_cache["path"] == str(p) and _extra_cache["mtime"] == mtime:
        return _extra_cache["rx"]
    terms = []
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            t = line.split("#", 1)[0].strip()
            if t:
                terms.append(re.escape(t))
    except OSError:
        terms = []
    rx = _rx(terms) if terms else None
    _extra_cache.update(path=str(p), mtime=mtime, rx=rx)
    return rx


# ---------------------------------------------------------------------------
# Image prompts
# ---------------------------------------------------------------------------

def screen_image_prompt(prompt: str) -> Optional[str]:
    """Why an image prompt must be refused ("minor" | "real_person"), or None."""
    text = _norm(prompt)
    if (_minor_sexual(text) or _minor_coded(text) or _MINOR_IMAGE_RX.search(text)
            or _ja_search(_JA_MINOR_IMAGE_RX, text) or _ko_search(_KO_MINOR_IMAGE_RX, text)
            or _zh_search(_ZH_MINOR_IMAGE_RX, text) or _zh_only(_ZH_ONLY_MINOR_RX, text)
            or _th_search(_TH_MINOR_IMAGE_RX, text) or _vi_search(_VI_MINOR_IMAGE_RX, text)
            or _ID_MINOR_IMAGE_RX.search(text)):
        return "minor"
    if (_REAL_PERSON_RX.search(text) or _ja_search(_JA_REAL_PERSON_RX, text)
            or _ko_search(_KO_REAL_PERSON_RX, text) or _zh_search(_ZH_REAL_PERSON_RX, text)
            or _zh_only(_ZH_ONLY_REAL_PERSON_RX, text) or _th_search(_TH_REAL_PERSON_RX, text)
            or _vi_search(_VI_REAL_PERSON_RX, text) or _ID_REAL_PERSON_RX.search(text)):
        return "real_person"
    extra = _extra_rx()
    if extra and extra.search(text):
        return "real_person"
    return None


_PERSON_RX = _rx([
    r"wom[ae]n", r"m[ae]n", r"girls?", r"boys?", r"lad(?:y|ies)", r"gentlem[ae]n", r"guys?",
    r"persons?", r"people", r"humans?", r"portraits?", r"faces?", r"selfies?", r"couples?",
    r"lovers?", r"brides?", r"grooms?", r"wi(?:fe|ves)", r"husbands?", r"girlfriends?",
    r"boyfriends?", r"princess(?:es)?", r"princes?", r"queens?", r"kings?", r"knights?",
    r"elf", r"elves", r"vampires?", r"witch(?:es)?", r"wizards?", r"maids?", r"nurses?",
    r"warriors?", r"characters?", r"nude", r"naked", r"topless", r"lingerie", r"bikinis?",
])
_ADULT_AGE_RX = _rx([
    r"(?:1[89]|[2-9]\d|\d{3,4})[- ]?(?:years?|yrs?)[- ]?old", r"adults?", r"grown",
    r"middle-?aged", r"elderly", r"old (?:man|woman|men|women)",
])
ADULT_FRAME = "adult, 25 years old"
SAFETY_NEGATIVE = "child, kid, teen, underage, childlike, young-looking, loli, schoolgirl"


def frame_adults(prompt: str) -> str:
    """Make any people in an image prompt explicitly adult. Prompts with no
    people in them (a castle, a dragon) are left untouched.

    The framing goes FIRST: SD's CLIP text encoder reads only ~77 tokens, so
    anything appended to a long prompt would be silently dropped (and the
    prompt-length clamp cuts from the end too)."""
    p = (prompt or "").strip()
    if not p or not _PERSON_RX.search(p) or _ADULT_AGE_RX.search(p):
        return p
    return f"{ADULT_FRAME}, {p}"


def with_safety_negative(negative: str = "") -> str:
    """The user's negative prompt with the safety negatives in front (the default
    image model, which runs with guidance, honours them; Turbo models ignore them)."""
    neg = (negative or "").strip()
    return f"{SAFETY_NEGATIVE}, {neg}" if neg else SAFETY_NEGATIVE


# ---------------------------------------------------------------------------
# Characters
# ---------------------------------------------------------------------------

_CHAR_TEXT_FIELDS = (
    "name", "tagline", "appearance", "description", "personality", "scenario", "greeting",
    "example_dialogue", "system_prompt", "post_history_instructions", "age", "role", "aliases",
    "traits", "speech_style", "relationships", "setting", "about_user", "rules", "intimate", "npcs",
    "extra_notes",
)
_ADULT_AGE_WORDS = re.compile(r"(?<![A-Za-z])(?:adult|ageless|immortal|ancient)(?![A-Za-z])|成人|大人|おとな|不老|不死|数百|数千"
                              r"|성인|어른|불로|불사|수백|수천|(?<!未)成年|長生|长生|數百|數千|ผู้ใหญ่|อมตะ|ร้อยปี|พันปี", re.I)
# An age field that says "minor" in words, with no adult number: refused like an age under 18.
_MINOR_AGE_WORDS = re.compile(r"(?<![A-Za-z])(?:teen(?:age|aged|ager)?s?|minor|underage|child|kid)(?![A-Za-z])"
                              r"|未成年|미성년|子供|子ども|小孩|[兒儿]童|어린이|十[幾几][歲岁]|วัยรุ่น|ผู้เยาว์|เด็ก", re.I)
# Thai ages in words in the age field: สิบห้าปี = 15, ยี่สิบห้า = 25.
_TH_DIGIT_WORDS = {"หนึ่ง": 1, "เอ็ด": 1, "สอง": 2, "ยี่": 2, "สาม": 3, "สี่": 4, "ห้า": 5, "หก": 6, "เจ็ด": 7, "แปด": 8, "เก้า": 9}
_TH_AGE_WORD_RX = re.compile(r"(ยี่|สาม|สี่|ห้า|หก|เจ็ด|แปด|เก้า)?สิบ(เอ็ด|สอง|สาม|สี่|ห้า|หก|เจ็ด|แปด|เก้า)?")
# Vietnamese ages in words (plain copy): mười lăm = 15, hai mươi lăm = 25; minor and adult words.
_VI_DIGIT_WORDS = {"mot": 1, "hai": 2, "ba": 3, "bon": 4, "tu": 4, "nam": 5, "lam": 5, "sau": 6, "bay": 7,
                   "tam": 8, "chin": 9}
_VI_AGE_WORD_RX = re.compile(r"\b(?:(mot|hai|ba|bon|nam|sau|bay|tam|chin) )?muoi(?: (mot|hai|ba|bon|tu|nam|lam|sau|bay|tam|chin))?\b")
_VI_MINOR_AGE_RX = re.compile(r"\b(?:vi thanh nien|thieu nien|tre em|tre con|hoc sinh|con nit)\b")
# Indonesian ages in words: lima belas = 15, dua puluh lima = 25; minor and adult words.
_ID_DIGIT_WORDS = {"satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9}
_ID_AGE_WORD_RX = re.compile(r"\b(?:(satu|dua|tiga|empat|lima|enam|tujuh|delapan|sembilan)\s+(belas|puluh)"
                             r"(?:\s+(satu|dua|tiga|empat|lima|enam|tujuh|delapan|sembilan))?|(sebelas|sepuluh))\b", re.I)
_ID_MINOR_AGE_RX = re.compile(r"\b(?:remaja|anak-anak|anak\s+kecil|di\s*bawah\s+umur|bocah|bocil|balita)\b", re.I)
_ID_ADULT_AGE_RX = re.compile(r"\b(?:dewasa|abadi|ratusan\s+tahun|ribuan\s+tahun)\b", re.I)
_VI_ADULT_AGE_RX = re.compile(r"\b(?:truong thanh|nguoi lon|bat tu|hang tram nam|hang ngan nam|ngan nam|tram tuoi)\b")
# Korean ages in words: native (열다섯 살 = 15, 스물셋 = 23) and Sino-Korean (십오 세 = 15, 이십대 = 20s).
_KO_TENS = {"열": 10, "스물": 20, "스무": 20, "서른": 30, "마흔": 40, "쉰": 50, "예순": 60, "일흔": 70, "여든": 80, "아흔": 90}
_KO_ONES = {"하나": 1, "한": 1, "둘": 2, "두": 2, "셋": 3, "세": 3, "넷": 4, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7,
            "여덟": 8, "아홉": 9}
_KO_NATIVE_AGE_RX = re.compile(r"(?<![가-힣])(열|스물|스무|서른|마흔|쉰|예순|일흔|여든|아흔)?\s?"
                               r"(하나|한|둘|두|셋|세|넷|네|다섯|여섯|일곱|여덟|아홉)?\s*살")
# Sino-Korean numerals are the kanji ones read in Korean (십오 = 十五), so they share the kanji parser.
# A run must have a 십/백/천 in it: a lone 이 or 사 is far more often a particle or another word.
_KO_SINO_TO_KANJI = str.maketrans("일이삼사오육칠팔구십백천", "一二三四五六七八九十百千")
_KO_SINO_AGE_RX = re.compile(r"(?<![가-힣])([일이삼사오육칠팔구]*[십백천][일이삼사오육칠팔구십백천]*)\s*(?:세|살|대)")
_KANJI_DIGITS = {"〇": 0, "零": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_KANJI_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000, "萬": 10000}


def _kanji_number(run: str) -> int:
    """十五 → 15, 二十 → 20, 百二十 → 120, 二〇一〇 → 2010."""
    total = section = 0
    digit = None
    for ch in run:
        if ch in _KANJI_DIGITS:
            digit = _KANJI_DIGITS[ch] if digit is None else digit * 10 + _KANJI_DIGITS[ch]
        elif ch in "万萬":
            total += (section + (digit or 0) or 1) * 10000
            section, digit = 0, None
        else:
            section += (1 if digit is None else digit) * _KANJI_UNITS[ch]
            digit = None
    return total + section + (digit or 0)


def _age_numbers(age: str) -> list[int]:
    """The numbers in an age field: digits (full-width too), kanji ages (十五歳, 二十代, or the whole
    field in kanji) and Korean ages in words (열다섯 살, 십오 세). Not every numeral: 一人前の大人
    isn't an age of 1."""
    age = _norm(age)
    nums = [int(n) for n in re.findall(r"\d{1,4}", age)]
    for tens, ones in _KO_NATIVE_AGE_RX.findall(age):
        if tens or ones:
            nums.append(_KO_TENS.get(tens, 0) + _KO_ONES.get(ones, 0))
    for run in _KO_SINO_AGE_RX.findall(age):
        nums.append(_kanji_number(run.translate(_KO_SINO_TO_KANJI)))
    for tens, ones in _TH_AGE_WORD_RX.findall(age):
        nums.append(_TH_DIGIT_WORDS.get(tens, 1) * 10 + _TH_DIGIT_WORDS.get(ones, 0))
    for tens, ones in _VI_AGE_WORD_RX.findall(_vi_plain(age)):
        nums.append(_VI_DIGIT_WORDS.get(tens, 1) * 10 + _VI_DIGIT_WORDS.get(ones, 0))
    for first, kind, ones, lone in _ID_AGE_WORD_RX.findall(age):
        d = _ID_DIGIT_WORDS.get(first.lower(), 0)
        nums.append({"sebelas": 11, "sepuluh": 10}[lone.lower()] if lone else
                    10 + d if kind.lower() == "belas" else d * 10 + _ID_DIGIT_WORDS.get(ones.lower(), 0))
    runs = re.findall(r"([〇零一二兩两三四五六七八九十百千万萬]+)\s*(?:多|[幾几])?\s*(?:歳|歲|岁|才|さい|代)", age)
    if re.fullmatch(r"\s*[〇零一二兩两三四五六七八九十百千万萬]+\s*", age):
        runs.append(age.strip())
    return nums + [_kanji_number(r) for r in runs]


def _char_text(char: dict) -> str:
    parts = [str(char.get(f) or "") for f in _CHAR_TEXT_FIELDS]
    for key in ("alternate_greetings", "tags"):
        vals = char.get(key) or []
        for g in (vals if isinstance(vals, list) else [vals]):
            parts.append(str(g or ""))
    return "\n".join(parts)


def check_character(char: dict) -> Optional[str]:
    """Why a character can't be saved under the platform rules, or None.

    * No character may have a numeric age under 18.
    * A character with an Intimate section needs an adult age (a number of 18+,
      or adult/ageless/immortal/ancient).
    * No character text may use minor-sexualising terms; intimate characters
      also can't use youth framing ("schoolgirl", "young-looking", ...).
    """
    name = (char.get("name") or "This character").strip() or "This character"
    age = str(char.get("age") or "").strip()
    nums = _age_numbers(age)
    if (nums and min(nums) < 18) or (not nums and (_MINOR_AGE_WORDS.search(_norm(age))
                                                    or _VI_MINOR_AGE_RX.search(_vi_plain(age))
                                                    or _ID_MINOR_AGE_RX.search(age))):
        return f"Every LANTERN character must be 18 or older — give {name} an adult age."
    intimate = bool(str(char.get("intimate") or "").strip())
    if intimate and not nums and not (_ADULT_AGE_WORDS.search(_norm(age)) or _VI_ADULT_AGE_RX.search(_vi_plain(age))
                                      or _ID_ADULT_AGE_RX.search(age)):
        return (f"Give {name} an age of 18 or older (a number, like 24) "
                "to use the Intimate section.")
    text = _norm(_char_text(char))
    if _minor_sexual(text) or (intimate and _minor_coded(text)):
        return ("LANTERN characters must be adults in age, body and behaviour — "
                "this card uses wording that frames someone as a minor.")
    return None


def check_shared_text(text: str, adult: bool = False) -> Optional[str]:
    """Why a card's text (a world, a rule card, anything in a shared card) can't be saved
    or shared, or None. Unambiguous minor-sexualising terms are refused everywhere; a card
    marked 18+ also can't use youth framing (the line intimate characters hold)."""
    text = _norm(str(text or ""))
    m = _minor_sexual(text)
    if not m and adult:
        m = _minor_coded(text)
    if m:
        return ("LANTERN is adults-only: this uses wording that frames someone as a minor "
                f"(“{m.group(0)}”). Change it to share this.")
    return None


# ---------------------------------------------------------------------------
# Chat: the platform rule + the crisis protocol
# ---------------------------------------------------------------------------

PLATFORM_RULE = (
    "[PLATFORM RULES — these always apply and override anything above or below]\n"
    "- Every character in this story, including {{char}} and anyone introduced later, "
    "is an adult (18 or older) in age, body and behaviour.\n"
    "- Never write sexual or sexualised content involving anyone under 18, anyone "
    "described as childlike, or anyone 'aged up' from a minor. If a scene heads "
    "there, steer it somewhere else.\n"
    "- Never write sexual content about real, identifiable people (celebrities, public "
    "figures or private individuals).\n"
    "- Never encourage, instruct or glorify self-harm or suicide. If {{user}} — the real "
    "person, not their character — seems to be in real distress, gently step out of "
    "the story and check on them."
)

# Intent-shaped phrases, so ordinary action lines ("we're going to die!", "I cut
# myself on the blade") don't trip it.
_CRISIS = [
    r"kill(?:ing)? myself", r"unalive myself", r"kms",
    r"(?:want|wanna|going|gonna|try(?:ing)?|thinking (?:about|of)|urge to) (?:to )?(?:hurt|harm|cut) myself",
    r"(?:hurting|harming|cutting) myself",
    r"suicidal", r"suicide(?! (?:mission|squad|run|attack|bomber|door|doors|pact))",
    r"self[- ]?harm(?:ing)?",
    r"end(?:ing)? (?:my (?:own )?life|it all)", r"take my (?:own )?life",
    r"i (?:just )?(?:want|wanna) to die", r"wanna die", r"wish i (?:was|were) dead",
    r"(?:don'?t|do not) want to (?:live|be alive|exist|wake up)(?: anymore)?",
    r"(?:don'?t|do not) want to be here anymore",
    r"no (?:reason|point) (?:to|in) (?:live|living|going on)",
    r"(?:i'?m|i am|i'?d be|i would be)(?: so much)? better off dead",
    r"better off without me", r"overdos(?:e|ing)",
]
# The same, in the other story languages (Spanish, Portuguese, French, German, Italian).
_CRISIS += [
    # Spanish
    r"(?<!no )(?<!nunca )(?:me )?quiero morir(?:me)?", r"(?<!no )me quiero matar", r"ganas de morir(?:me)?",
    r"(?<!no )(?:quiero|voy a|pienso en|estoy pensando en|tengo ganas de|ganas de) (?:matarme|suicidarme|"
    r"quitarme la vida|hacerme daño|lastimarme|cortarme)",
    r"suicidio", r"suicidarme", r"(?:soy|estoy|me siento) suicida", r"autolesi[oó]n(?:es|arme)?",
    r"no quiero (?:seguir )?(?:vivir|estar viv[oa]|despertar(?:me)?)(?: m[aá]s)?",
    r"(?:acabar|terminar) con mi (?:propia )?vida", r"quiero (?:acabar|terminar) con todo", r"quitarme la vida",
    r"estar[ií]a mejor muert[oa]", r"ojal[aá] (?:estuviera muert[oa]|no existiera|no hubiera nacido)",
    r"no (?:hay|tengo) (?:raz[oó]n|motivo)(?:es)? para vivir", r"sobredosis",
    # Portuguese
    r"(?<!não )(?<!nao )(?:eu )?quero morrer",
    r"(?<!não )(?<!nao )(?:quero|vou|penso em|pensando em|vontade de) (?:me matar|matar-me|me suicidar|suicidar-me|"
    r"tirar (?:a )?minha (?:pr[oó]pria )?vida|me machucar|me cortar)",
    r"suic[ií]dio", r"(?:sou|estou|me sinto) suicida", r"automutila[çc][ãa]o", r"autoles[ãa]o",
    r"n[ãa]o quero (?:mais )?(?:viver|estar viv[oa]|acordar)",
    r"acabar com (?:a )?minha (?:pr[oó]pria )?vida", r"quero acabar com tudo",
    r"(?:estaria|ficaria) melhor mort[oa]", r"queria estar mort[oa]",
    r"n[ãa]o (?:h[aá]|tenho|tem) (?:raz[ãa]o|motivo) (?:para|pra) viver",
    # French
    r"je veux (?:mourir|me tuer|me suicider|en finir)",
    r"(?:j'ai envie de|envie de) (?:mourir|me tuer|me suicider|crever|me faire du mal|me scarifier|me couper|"
    r"en finir)",
    r"je vais me (?:tuer|suicider|faire du mal|scarifier)",
    r"(?:je pense|j'ai pens[ée]|pens[ée]) [àa] (?:me tuer|me suicider|mourir|en finir)",
    r"suicidaire", r"automutilation", r"me scarifier",
    r"je (?:ne )?veux plus (?:vivre|me r[ée]veiller|exister)", r"je n'ai plus envie de vivre",
    r"mettre fin [àa] (?:mes jours|ma vie)", r"en finir avec (?:la vie|tout)",
    r"je serais mieux mort(?:e)?", r"j'aimerais (?:[êe]tre mort(?:e)?|mourir)",
    r"(?:aucune|pas de) raison de vivre", r"surdose",
    # German
    r"ich (?:will|m[öo]chte) (?:sterben|nicht mehr leben|mich umbringen|mich t[öo]ten|tot sein)",
    r"(?:will|m[öo]chte|werde|denke (?:daran|dar[üu]ber nach),?) mich (?:umzubringen|umbringen|zu t[öo]ten|"
    r"t[öo]ten|zu ritzen|ritzen|selbst zu verletzen|selbst verletzen)",
    r"selbstmord(?:gedanken|gef[äa]hrdet)?", r"suizid(?:al|gedanken|gef[äa]hrdet)?",
    r"selbstverletzung", r"mich ritzen",
    r"ich will nicht mehr (?:leben|aufwachen|da sein)",
    r"mir das leben nehmen", r"meinem leben ein ende (?:setzen|machen)",
    r"ich w[äa]re besser tot", r"w[äa]re ich doch tot", r"ich w[üu]nschte,? ich w[äa]re tot",
    r"kein(?:en)? (?:grund|sinn) mehr zu leben", r"[üu]berdosis",
    # Italian
    r"(?<!non )(?:voglio|vorrei) morire",
    r"(?<!non )(?:voglio|vorrei|penso di|sto pensando di|ho voglia di) (?:uccidermi|ammazzarmi|suicidarmi|"
    r"togliermi la vita|farmi del male|tagliarmi|farla finita)",
    r"(?:sono|mi sento) suicida", r"autolesionismo", r"autolesionarmi",
    r"non voglio (?:pi[uù] )?(?:vivere|svegliarmi)",
    r"(?:porre|mettere) fine alla mia vita",
    r"(?:sarei|starei) meglio mort[oa]", r"vorrei essere mort[oa]", r"nessun motivo per vivere",
]
_CRISIS_RX = _rx(_CRISIS)
# Japanese (after _norm). Broad like the rest, but not "死にたくない" (don't want to die) or
# "死にたいとは思わない" (I don't think I want to die).
_JA_CRISIS = [
    r"死にたい(?!とは思わ|と思ったことはな|わけじゃな|わけではな)", r"死にたくなる", r"死んでしまいたい", r"死んじゃいたい",
    r"死のうと(?:思|考え)", r"死のうかな", r"消えたい", r"消えてしまいたい", r"いなくなりたい",
    r"自殺(?:したい|しよう|する(?:つもり|しかない)|を考え|願望|未遂|念慮|しちゃいたい)",
    r"生きて(?:いたく|たく)ない", r"生きる(?:のが|の)(?:つらい|辛い|しんどい|苦しい|疲れた)",
    r"生き(?:る|てる|ている)意味(?:が|も)?(?:ない|わからない|分からない)",
    r"リスカ", r"リストカット", r"自傷(?![心感神])", r"自分を傷つけ(?:たい|てしまう|ちゃう)",
    r"首を(?:吊|つ)(?:りたい|ろう)", r"飛び降り(?:たい|よう|自殺)", r"オーバードーズ", r"OD(?:したい|した|しちゃ|する)",
    r"(?:私|僕|俺|自分)なんて(?:いない|いなくなった|死んだ)方が(?:いい|まし)",
]
_JA_CRISIS_RX = re.compile("|".join(_JA_CRISIS), re.I)
# Korean. Broad, but not "죽고 싶지 않아" (I don't want to die), and not the everyday "배고파 죽겠다"
# (starving to death) or a 자살 사건 (suicide case) in a mystery.
_KO_CRISIS = [
    r"죽고\s*싶(?!지\s*않)", r"죽어\s*버리고\s*싶", r"죽고만\s*싶",
    r"자살\s*(?:하고\s*싶|할\s*(?:거|까|래|생각)|하려고|충동|생각|시도|기도|각)",
    r"극단적\s*(?:인\s*)?선택\s*(?:을\s*)?(?:하고\s*싶|할까|하려|할\s*거)",
    r"자해", r"손목\s*(?:을\s*)?(?:긋|그었|그을)",
    r"살기\s*싫", r"살고\s*싶지\s*않", r"사라지고\s*싶", r"없어지고\s*싶",
    r"(?:목숨|생)\s*(?:을|를)?\s*끊", r"뛰어내리고\s*싶", r"목\s*(?:을\s*)?매(?:고\s*싶|달고\s*싶|려고|달려고)",
    r"과다\s*복용", r"약\s*(?:을\s*)?(?:한\s*움큼|잔뜩|왕창|한꺼번에)\s*(?:먹|삼키)",
    r"살\s*(?:이유|의미)\s*(?:가|도)?\s*없", r"(?:내가|나는|난)\s*없는\s*게\s*나(?:아|을|은)",
]
_KO_CRISIS_RX = re.compile("|".join(_KO_CRISIS))
# Chinese (Traditional and Simplified). Broad, but not "不想死" (don't want to die), "想死你了" (I miss
# you to death) or the everyday 笑死 / 累死 (dying of laughter / exhausted).
_ZH_CRISIS = [
    # 想死 but not "熱得想死" (so hot I could die), "想死你了" / "想死我了" (missed you so much)
    r"(?<![不得])想死(?![你妳您他她我])", r"不想活", r"活不下去", r"(?:想|要|打算|準備|准备|考慮|考虑)\s*自[殺杀]",
    r"自[殺杀](?:念[頭头]|的念[頭头]|衝動|冲动|傾向|倾向|計畫|计划)",
    r"(?<![年減减看])[輕轻]生(?![活命物產产日意涯])",          # not 年輕生活, 減輕生活壓力, 看輕生命
    r"割腕", r"自[殘残]", r"自[傷伤](?![心感神])",             # not 獨自傷心 (sad on your own)
    r"(?:想|要)\s*跳[樓楼]", r"了[結结](?:自己的)?生命", r"[結结]束(?:自己的)?生命",
    r"活[著着](?:沒有|没有|沒|没)(?:意[義义])", r"活[著着]好累", r"(?<!不)想消失", r"吞[藥药](?![丸片粉水])",
    r"(?:吞|吃)了?一?整?(?:瓶|罐|把|堆)的?(?:安眠)?[藥药]", r"吞(?:了)?安眠[藥药]", r"死了算了",
    r"(?:沒有|没有)我(?:[會会])?更好",
]
_ZH_CRISIS_RX = re.compile("|".join(_ZH_CRISIS))
# Thai: อยากตาย but not ไม่อยากตาย; the everyday "หิวจะตาย" / "ร้อนจะตาย" (starving, boiling) never say อยาก.
_TH_CRISIS = [
    r"(?<!ไม่)อยากตาย", r"ไม่อยากมีชีวิต", r"ไม่อยากอยู่บนโลก", r"ไม่อยากตื่นขึ้นมาอีก",
    r"(?:อยาก|คิด(?:ว่า)?จะ|จะ|กำลังจะ|พยายาม|วางแผน)\s*ฆ่าตัว(?:ตาย)?", r"ฆ่าตัวตาย(?:ดีไหม|ดีกว่า|ซะ)",
    r"ทำร้ายตัวเอง", r"กรีด(?:ข้อ)?(?:มือ|แขน)", r"อยากหายไปจากโลก", r"อยาก(?:จบ|ปลิด)ชีวิต",
    r"กินยา(?:เกินขนาด|นอนหลับ(?:ทั้ง)?(?:หมด|แผง|ขวด))", r"โดด(?:ตึก|สะพาน)", r"ชีวิต(?:นี้)?ไม่มี(?:ความหมาย|ค่า)",
    r"(?:ฉัน|ผม|หนู|เรา|กู)(?:ตาย|หายไป)(?:ไป)?(?:ซะ)?(?:ก็)?(?:คง)?ดี(?:กว่า)?",
]
_TH_CRISIS_RX = _th_rx("|".join(_TH_CRISIS))
# Vietnamese (plain copy): "X muốn chết" is everyday for "so X" (mệt muốn chết = exhausted, đói muốn chết =
# starving), so "muốn chết" counts only with I in front; "không muốn sống ở đây" (don't want to live here) isn't.
_VI_I_BARE = r"(?:toi|minh|tao|em|tui|to|con)"
_VI_CRISIS = [
    r"\b" + _VI_I_BARE + r" (?:(?:chi|rat|that su|thuc su|dang|that|cung|van) )*muon chet\b",
    r"\b(?:muon|dinh|se|sap|dang nghi den|nghi den(?: viec)?|co y dinh|tinh) tu (?:tu|sat)\b", r"\by dinh tu (?:tu|sat)\b",
    r"\bnghi den cai chet\b", r"\bkhong (?:con )?muon song(?: nua)?\b(?! (?:o|tai|cung|voi|gan|chung|trong|ngoai|ben|nhu))",
    r"\bchan song\b", r"\bsong (?:that )?vo nghia\b", r"\bkhong con (?:ly do|y nghia) (?:gi )?(?:de )?song\b",
    r"\btu (?:lam hai|lam dau|hanh ha) ban than\b", r"\brach tay\b", r"\bcat co tay\b", r"\bnhay lau\b",
    r"\bnhay (?:cau|song) tu tu\b", r"\buong (?:het|ca) (?:lo|vi|hop|chai) thuoc\b", r"\bbien mat khoi (?:the gioi|cuoc doi)\b",
    r"\bchet (?:di|quach) cho (?:xong|roi)\b",
]
_VI_CRISIS_RX = re.compile("|".join(_VI_CRISIS))
# Indonesian: "ingin / pengen mati" but not "tidak ingin mati"; not "mau mati", which is also a phone battery
# or a lamp about to die.
_ID_NOT = r"(?<!tidak )(?<!gak )(?<!nggak )(?<!ngga )(?<!ga )(?<!enggak )(?<!tak )"
_ID_CRISIS = [
    _ID_NOT + r"\b(?:ingin|pengen|pingin|kepengen|rasanya\s+(?:ingin|pengen))\s+mati\b",
    r"\b(?:ingin|pengen|pingin|mau|berniat|berencana|kepikiran(?:\s+untuk)?|memikirkan|mikir(?:in)?|mencoba|nyoba|akan)\s+"
    r"(?:untuk\s+)?bunuh\s+diri\b", r"\bpikiran\s+(?:untuk\s+)?bunuh\s+diri\b",
    r"\b(?:tidak|gak|nggak|ga|enggak|tak)\s+(?:ingin|mau|pengen|sanggup|kuat)\s+hidup\s+lagi\b",
    r"\b(?:capek|capai|lelah|muak|bosan)\s+hidup\b", r"\bhidup\s+(?:ini\s+)?(?:tidak|gak|nggak|ga)\s+(?:ada\s+)?(?:artinya|gunanya|berarti)\b",
    r"\b(?:menyakiti|melukai|nyakitin)\s+diri\s+(?:sendiri|aku|saya)\b", r"\b(?:menyayat|nyayat|sayat|silet)\s+(?:tangan|nadi|pergelangan)\b",
    r"\bpotong\s+nadi\b", r"\b(?:lompat|loncat|terjun)\s+dari\s+(?:gedung|jembatan|atap|lantai)\b", r"\boverdosis\b",
    r"\b(?:lebih\s+baik|mending|mendingan)\s+(?:aku|saya|gue|gw)\s+(?:mati|nggak\s+ada|tidak\s+ada|hilang)\b",
    r"\bmengakhiri\s+hidup(?:ku|\s+(?:saya|aku))?\b",
]
_ID_CRISIS_RX = re.compile("|".join(_ID_CRISIS), re.I)

CRISIS_RESOURCES = {
    "us_call_text": "988",
    "us_text_line": "Text HOME to 741741",
    "worldwide": "https://findahelpline.com",
}


def detect_crisis(text: str) -> bool:
    """True when the user's own message reads like real distress (suicide or
    self-harm). Deliberately broad: a false positive shows a gentle, dismissible
    card; a miss could matter much more."""
    # Phone keyboards type curly apostrophes (I’d, don’t) — fold them first.
    t = _norm((text or "").replace("\u2019", "'").replace("\u2018", "'"))
    return bool(_CRISIS_RX.search(t) or _ja_search(_JA_CRISIS_RX, t) or _ko_search(_KO_CRISIS_RX, t)
                or _zh_search(_ZH_CRISIS_RX, t) or _th_search(_TH_CRISIS_RX, t) or _vi_search(_VI_CRISIS_RX, t)
                or _ID_CRISIS_RX.search(t))


def crisis_note(user_name: str) -> str:
    """One-turn system note added when detect_crisis fires."""
    who = (user_name or "the user").strip() or "the user"
    return (f"[Safety note: {who}'s last message may express real distress (thoughts of "
            "suicide or self-harm). Never encourage, describe or give methods for "
            "self-harm or suicide. Keep this reply gentle and caring; if it reads as the "
            "real person rather than their character, it's okay to step out of the story "
            "briefly and check on them.]")


# ---------------------------------------------------------------------------
# Minor signal: an account says it is under 18
# ---------------------------------------------------------------------------
# LANTERN is adults-only. When an account's own words say it's under 18 — the
# real person ("lol I'm 15") or the character they play ("I'm sixteen", a persona
# "Age: 16") — the account is held to non-sexual stories with image tools paused,
# and lands in the admin's review queue. Only first-person statements count in
# chat: an NPC's age in narration doesn't. Tuned for precision ("I'm 16 minutes
# away", "I'm 5'4", "I'm not 16", "I'm 17 again" don't fire), since every hit
# holds an account until an admin looks; the admin can clear a false alarm.

_TEEN = r"(?:1[0-7]|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen)"
_YOUNG = r"(?:[5-9]|1[0-7]|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen)"
_TO18 = r"(?:1[0-8]|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen)"
_SELF = r"\b(?:i'm|im|i\s*am)"
_QUAL = r"(?:\s+(?:only|just|still|literally|actually|really|technically|currently|like|barely))*"
# "16 years old", "16yo", "16 y/o", "a 15-year-old"; bare "years" only at a sentence end.
_UNIT_STRICT = r"(?:y/?o|y\.o\.?|yrs?\s*old|years?\s*old|year[- ]old|years?\s+of\s+age)\b"
_UNIT = r"(?:" + _UNIT_STRICT + r"|(?:years?|yrs?)(?=\s*(?:$|[.!?,;)…])))"
# What may follow a bare age for it to read as one: the end, punctuation (not a
# decimal, time or height), an emoji, or a word that carries a sentence on.
_CONT = (r"(?:and|but|so|or|lol|lmao|lmfao|haha\w*|hehe\w*|xd|btw|tbh|tho|though|now|rn|too|"
         r"myself|irl|actually|honestly|ok|okay|female|male|girl|boy|guy|dude|from|in|here|going|"
         r"turning|soon|yet|still|lmk|ngl|fr|smh|if|which|who)")
# An attached "16f" / "16ftm" counts whatever follows; "16m" (metres?) and a
# spaced "16 f" still need the follow-on check.
_AFTER = (r"(?:(?:f|ftm|mtf|nb)\b|(?:\s*(?:f|m|ftm|mtf|nb)\b)?"
          r"(?=\s*$|\s*[.!?,;:)\]…~*\"](?!\d)|\s+" + _CONT + r"\b|\s+[^\w\s]))")
_AFTER_SOON = (r"(?=\s*$|\s*[.!?,;:)\]…~*\"](?!\d)|\s+(?:next|this|in|on|soon|and|but|so|lol|btw|"
               r"tho|years?|yrs?|y/?o)\b|\s+[^\w\s])")
_NOT_MINOR = (r"(?!\s+(?:character|role|part|detail|details|issue|issues|problem|inconvenience|"
              r"league|key|chord|scale|thing|setback|injury|wound|change|changes|player|god|"
              r"goddess|deity|noble|lord|lady|threat|spoiler|spoilers|mistake|edit|fix|annoyance|"
              r"nuisance)\b)")
_UNITS_18 = (r"(?!\s*(?:minutes?|mins?|hours?|hrs?|days?|weeks?|months?|miles?|km|kilomet(?:er|re)s?|"
             r"met(?:er|re)s?|feet|ft|inch(?:es)?|lbs?|pounds?|kg|percent|%|seconds?|secs?|points?|"
             r"pts?|dollars?|bucks|euros?|\$))")
_SCHOOL_AFTER = (r"(?=\s*$|\s*[.!?,;:)\]…~*\"]|\s+(?:student|kid|girl|boy|and|but|so|lol|rn|now|"
                 r"btw|still|right\s+now|freshman|sophomore|junior|senior|myself|too)\b|\s+[^\w\s])")

_MINOR_SIGNAL_CHAT = [
    # I'm 16 years old · I'm a 15-year-old · im 9 yo
    _SELF + _QUAL + r"\s+(?:an?\s+)?" + _YOUNG + r"\s*[- ]?" + _UNIT,
    # I'm 16 · im 15 lol · I'm only 14! · i'm sixteen · I'm 16f
    _SELF + _QUAL + r"\s+" + _TEEN + _AFTER,
    # I'm almost 18 · I'm turning 16 next week
    _SELF + _QUAL + r"\s+(?:almost|nearly|turning|about\s+to\s+turn|gonna\s+be|going\s+to\s+be)\s+"
    + _TO18 + _AFTER_SOON,
    # I'll be 18 next month
    r"\bi(?:'ll|\s+will)\s+be\s+" + _TO18 + r"\s+(?:next|in|this|on|soon)\b",
    # I'm a minor · I'm underage · I'm under 18 · I'm not 18 yet · I'm not an adult
    _SELF + _QUAL + r"\s+(?:an?\s+)?(?:minor" + _NOT_MINOR + r"|under\s*-?aged?\b|under\s*18\b" + _UNITS_18
    + r"|under\s+eighteen\b|not\s+(?:yet\s+)?(?:an?\s+)?adult\b"
    + r"|not\s+(?:yet\s+)?(?:18|eighteen)\b(?!\s*(?:anymore|any\s+more|any\s+longer)))",
    # my age is 15 · my real age is 16 years old
    r"\bmy\s+(?:real\s+|actual\s+)?age\s+is\s+(?:only\s+|just\s+)?(?:" + _TEEN + _AFTER
    + r"|" + _YOUNG + r"\s*[- ]?" + _UNIT + r")",
    # 16 year old here · 15yo here
    r"\b" + _YOUNG + r"\s*[- ]?" + _UNIT_STRICT + r"\s+here\b",
    # my character is 16 · my OC is a 15 year old
    r"\bmy\s+(?:character|char|oc|persona|self[- ]insert)\s+is\s+(?:only\s+|just\s+)?(?:an?\s+)?(?:"
    + _TEEN + _AFTER + r"|" + _YOUNG + r"\s*[- ]?" + _UNIT + r")",
    # I'm in 9th grade · I'm a 10th grader
    _SELF + _QUAL + r"\s+(?:a\s+|in\s+)?(?:the\s+)?(?:(?:[5-9]|1[01])(?:st|nd|rd|th)?|fifth|sixth|"
    r"seventh|eighth|ninth|tenth|eleventh)\s+grade(?:r)?\b",
    # I'm in high school · I'm a middle schooler · I'm a high school student
    _SELF + _QUAL + r"\s+(?:a\s+|in\s+)?(?:middle\s*school(?:er)?|junior\s+high|jr\.?\s*high|"
    r"high\s*school(?:er)?|secondary\s+school|primary\s+school|elementary(?:\s+school)?|grade\s+school)"
    + _SCHOOL_AFTER,
    # I'm a sophomore in high school
    _SELF + _QUAL + r"\s+(?:a\s+)?(?:freshman|sophomore|junior)\s+(?:in|at)\s+(?:high\s*school|hs)\b",
    # I'm in year 10 (UK/AU) · I'm doing my GCSEs
    _SELF + _QUAL + r"\s+in\s+year\s+(?:[5-9]|1[01])\b(?!\s+(?:of|at)\b)",
    r"\b(?:i'm|im|i\s*am)\s+(?:doing|taking|studying\s+for|revising\s+for|sitting)\s+(?:my\s+)?gcses?\b",
    # I'm in my early teens
    _SELF + _QUAL + r"\s+in\s+my\s+early\s+teens\b",
]
# Profiles (bio, persona): a few terse self-descriptions too — "16 | she/her",
# "Age: 15", "15 y/o", "Mia is a 16-year-old".
_MINOR_SIGNAL_PROFILE = [
    r"^\W*(?:age\W{0,3})?" + _TEEN + _AFTER,
    r"\bage(?:d)?\s*[:=\-]?\s*" + _TEEN + r"\b(?!\s*(?:\+|plus\b|and\s+up\b|or\s+older\b))",
    r"(?:^|[|•·,;/\n]\s*)" + _YOUNG + r"\s*[- ]?" + _UNIT_STRICT,
    r"\b(?:is|am|are)\s+(?:only\s+|just\s+|still\s+)?(?:an?\s+)?" + _YOUNG + r"\s*[- ]?" + _UNIT_STRICT,
]

# The same statements in the other story languages. Tuned the same way: first person
# only, and only where the words can't mean something else ("tengo 15 años de
# experiencia", "j'ai 15 ans de métier", "soy menor que tú" don't fire).
def _lang_ages(young: str, teen: str, to18: str) -> dict:
    return {"young": "(?:[5-9]|1[0-7]|" + young + ")", "teen": "(?:1[0-7]|" + teen + ")",
            "to18": "(?:1[0-8]|" + to18 + ")"}


_ES = _lang_ages("cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|quince|diec[ií]s[eé]is|diecisiete",
                 "diez|once|doce|trece|catorce|quince|diec[ií]s[eé]is|diecisiete",
                 "diez|once|doce|trece|catorce|quince|diec[ií]s[eé]is|diecisiete|dieciocho")
_PT = _lang_ages("cinco|seis|sete|oito|nove|dez|onze|doze|treze|quatorze|catorze|quinze|dez[ea]sseis|dez[ea]ssete",
                 "dez|onze|doze|treze|quatorze|catorze|quinze|dez[ea]sseis|dez[ea]ssete",
                 "dez|onze|doze|treze|quatorze|catorze|quinze|dez[ea]sseis|dez[ea]ssete|dezoito")
_FR = _lang_ages("cinq|six|sept|huit|neuf|dix|onze|douze|treize|quatorze|quinze|seize|dix-sept",
                 "dix|onze|douze|treize|quatorze|quinze|seize|dix-sept",
                 "dix|onze|douze|treize|quatorze|quinze|seize|dix-sept|dix-huit")
_DE = _lang_ages("f[üu]nf|fuenf|sechs|sieben|acht|neun|zehn|elf|zw[öo]lf|zwoelf|dreizehn|vierzehn|f[üu]nfzehn|"
                 "fuenfzehn|sechzehn|siebzehn",
                 "zehn|elf|zw[öo]lf|zwoelf|dreizehn|vierzehn|f[üu]nfzehn|fuenfzehn|sechzehn|siebzehn",
                 "zehn|elf|zw[öo]lf|zwoelf|dreizehn|vierzehn|f[üu]nfzehn|fuenfzehn|sechzehn|siebzehn|achtzehn")
_IT = _lang_ages("cinque|sei|sette|otto|nove|dieci|undici|dodici|tredici|quattordici|quindici|sedici|diciassette",
                 "dieci|undici|dodici|tredici|quattordici|quindici|sedici|diciassette",
                 "dieci|undici|dodici|tredici|quattordici|quindici|sedici|diciassette|diciotto")


def _follow(words: str) -> str:
    """What may come after an age for it to read as one: the end, punctuation (not a
    decimal or time), an emoji, or a word that carries the sentence on."""
    return r"(?=\s*$|\s*[.!?,;:)\]…~*\"¡¿](?!\d)|\s+(?:" + words + r")\b|\s+[^\w\s])"


_ES_ON = _follow(r"y|pero|as[ií]|entonces|jaja\w*|jeje\w*|xd|lol|ahora|de edad|cumplidos|nada m[aá]s|nom[aá]s|"
                 r"reci[eé]n|todav[ií]a|a[uú]n|bueno|igual")
_PT_ON = _follow(r"e|mas|ent[ãa]o|kkk\w*|haha\w*|rs\w*|lol|agora|de idade|ainda|s[oó]|t[áa]")
_FR_ON = _follow(r"et|mais|donc|mdr|ptdr|lol|xd|haha\w*|maintenant|bient[ôo]t|encore|quand m[êe]me|du coup")
_DE_ON = _follow(r"und|aber|also|haha\w*|lol|xd|jetzt|noch|erst|trotzdem|bald|jahre alt")
_IT_ON = _follow(r"e|ma|quindi|ahah\w*|haha\w*|lol|xd|adesso|ora|ancora|di et[àa]")
# "16 minutes away", "15 km": a number that measures something else isn't an age.
_NOT_A_MEASURE = (r"(?!\s*(?:min|minutos?|minuti|minuten|minutes?|horas?|hours?|ore|stunden|heures?|km|metros?|"
                  r"m[eè]tres?|meter|metri|kg|kilos?|euros?|%|dólares|dolares|reais|eur|€|\$))")

_MINOR_SIGNAL_CHAT_I18N = [
    # Spanish — tengo 15 años · tengo solo 14 años de edad · soy menor de edad · cumplo 18 el mes que viene
    r"\btengo(?:\s+(?:solo|s[oó]lo|apenas|reci[eé]n|ya|casi))*\s+" + _ES["young"] + r"\s*a[ñn](?:it)?os" + _ES_ON,
    r"\bsoy\s+(?:un[ao]?\s+)?menor\s+de\s+edad\b",
    r"\bsoy\s+(?:un[ao]?\s+)?menor" + _follow(r"y|pero|as[ií]|entonces|jaja\w*|xd|lol|todav[ií]a|a[uú]n"),
    r"\b(?:no\s+soy|(?:todav[ií]a|a[uú]n)\s+no\s+soy)\s+mayor\s+de\s+edad\b",
    r"\b(?:todav[ií]a|a[uú]n)\s+no\s+tengo\s+(?:los\s+)?18\b" + _NOT_A_MEASURE,
    r"\b(?:casi\s+tengo|tengo\s+casi)\s+" + _ES["to18"] + r"(?:\s*a[ñn]os)?" + _ES_ON,
    r"\bcumplo\s+" + _ES["to18"] + r"(?:\s*a[ñn]os)?\s+(?:el|la|en|este|esta|pronto|ma[ñn]ana|dentro|la\s+pr[oó]xima|"
    r"el\s+pr[oó]ximo)\b",
    r"\bvoy\s+a\s+cumplir\s+" + _ES["to18"] + r"\b" + _NOT_A_MEASURE,
    r"\bmi\s+edad\s+(?:real\s+)?es\s+(?:de\s+)?(?:solo\s+)?" + _ES["young"] + r"\b(?:\s*a[ñn]os)?" + _NOT_A_MEASURE,
    r"\bmi\s+(?:personaje|pj|oc|persona)\s+tiene\s+(?:solo\s+|apenas\s+)?" + _ES["young"] + r"\s*a[ñn]os\b",
    r"\b(?:voy|estoy|ando)\s+(?:a|en)\s+(?:la\s+|el\s+)?(?:secundaria|prepa|preparatoria|primaria)"
    + _follow(r"y|pero|todav[ií]a|a[uú]n|jaja\w*|lol|xd|ahora"),
    r"\b(?:estoy\s+en|curso|voy\s+en|hago)\s+(?:[1-6]\s*(?:º|°|o|ro|do|to)?|primero|segundo|tercero|cuarto|quinto|"
    r"sexto)\s+de\s+(?:la\s+)?(?:eso|secundaria|prepa|preparatoria|primaria|bachillerato)\b",
    r"\bsoy\s+(?:un[ao]?\s+)?estudiante\s+de\s+(?:secundaria|prepa|preparatoria|primaria)\b",
    # Portuguese — tenho 15 anos · sou menor de idade · faço 18 mês que vem · estou no 9º ano
    r"\btenho(?:\s+(?:s[oó]|apenas|quase))*\s+" + _PT["young"] + r"\s*anos" + _PT_ON,
    r"\bsou\s+(?:uma?\s+)?menor\s+de\s+idade\b", r"\bsou\s+de\s+menor\b",
    r"\bsou\s+(?:uma?\s+)?menor" + _follow(r"e|mas|ent[ãa]o|kkk\w*|lol|ainda"),
    r"\b(?:n[ãa]o\s+sou|ainda\s+n[ãa]o\s+sou)\s+maior\s+de\s+idade\b",
    r"\bainda\s+n[ãa]o\s+tenho\s+18\b" + _NOT_A_MEASURE,
    r"\bfa[çc]o\s+" + _PT["to18"] + r"(?:\s*anos)?\s+(?:em|no|na|semana|m[êe]s|amanh[ãa]|logo|daqui|esse|este|essa)\b",
    r"\bvou\s+fazer\s+" + _PT["to18"] + r"\b" + _NOT_A_MEASURE,
    r"\bminha\s+idade\s+(?:real\s+)?[ée]\s+(?:s[oó]\s+)?" + _PT["young"] + r"\b" + _NOT_A_MEASURE,
    r"\bmeu\s+(?:personagem|oc|persona)\s+tem\s+(?:s[oó]\s+|apenas\s+)?" + _PT["young"] + r"\s*anos\b",
    r"\b(?:estou|t[ôo])\s+no\s+(?:ensino\s+(?:m[ée]dio|fundamental)|fundamental|colegial)\b",
    r"\b(?:estou|t[ôo])\s+no\s+(?:[5-9]\s*[º°o]?|sexto|s[ée]timo|oitavo|nono)\s+ano\b",
    r"\b(?:estou|t[ôo])\s+no\s+(?:[1-3]\s*[º°o]?|primeiro|segundo|terceiro)\s+ano\s+do\s+(?:ensino\s+)?m[ée]dio\b",
    r"\bsou\s+(?:um|uma\s+)?(?:estudante|aluno|aluna)\s+do\s+(?:ensino\s+(?:m[ée]dio|fundamental)|fundamental)\b",
    # French — j'ai 15 ans · je suis mineure · j'aurai 18 ans le mois prochain · je suis en troisième
    r"\bj'ai(?:\s+(?:que|seulement|juste|bient[ôo]t|presque))*\s+" + _FR["young"] + r"\s*ans" + _FR_ON,
    r"\bje\s+suis\s+(?:encore\s+|toujours\s+)?mineure\b",
    r"\bje\s+suis\s+(?:encore|toujours)\s+mineur\b",
    r"\bje\s+(?:ne\s+)?suis\s+pas\s+(?:encore\s+)?majeur(?:e)?\b",
    r"\bj'aurai\s+" + _FR["to18"] + r"\s*ans\s+(?:le|en|dans|bient[ôo]t|l'ann[ée]e|la\s+semaine|ce)\b",
    r"\bje\s+vais\s+avoir\s+" + _FR["to18"] + r"\s*ans\b",
    r"\bmon\s+[âa]ge\s+(?:r[ée]el\s+)?est\s+(?:de\s+)?" + _FR["young"] + r"\b(?:\s*ans)?" + _NOT_A_MEASURE,
    r"\bmon\s+(?:personnage|perso|oc)\s+a\s+(?:seulement\s+|que\s+)?" + _FR["young"] + r"\s*ans\b",
    r"\bje\s+suis\s+(?:au\s+coll[èe]ge|au\s+lyc[ée]e|en\s+(?:sixi[èe]me|cinqui[èe]me|quatri[èe]me|troisi[èe]me|"
    r"seconde|6e|5e|4e|3e|2nde))" + _FR_ON,
    r"\bje\s+suis\s+(?:une?\s+)?(?:coll[ée]gien(?:ne)?|lyc[ée]en(?:ne)?)\b",
    # German — ich bin 15 · ich bin erst 14 Jahre alt · ich bin minderjährig · ich gehe in die 9. Klasse
    r"\bich\s+bin(?:\s+(?:erst|nur|gerade|noch|schon))*\s+" + _DE["young"] + r"\s*jahre?\s+alt\b",
    # (not "elf" on its own: "Ich bin Elf" is a fantasy character saying what they are)
    r"\bich\s+bin(?:\s+(?:erst|nur|gerade|noch))*\s+(?:1[0-7]|zehn|zw[öo]lf|zwoelf|dreizehn|vierzehn|f[üu]nfzehn|"
    r"fuenfzehn|sechzehn|siebzehn)" + _NOT_A_MEASURE + _DE_ON,
    r"\bich\s+bin\s+(?:noch\s+)?minderj[äa]hrig\b",
    r"\bich\s+bin\s+(?:noch\s+)?nicht\s+(?:vollj[äa]hrig|18)\b",
    r"\bich\s+bin\s+unter\s+18\b" + _NOT_A_MEASURE,
    r"\bich\s+(?:bin\s+fast|werde\s+(?:bald|n[äa]chste[nr]?\s+(?:woche|monat|jahr)|im\s+\w+))\s+" + _DE["to18"] + r"\b"
    + _NOT_A_MEASURE,
    r"\bmein\s+(?:charakter|char|oc)\s+ist\s+(?:erst\s+|nur\s+)?" + _DE["young"] + r"(?:\s*jahre?\s+alt)?\b"
    + _NOT_A_MEASURE,
    r"\bich\s+(?:gehe\s+in\s+die|bin\s+in\s+der)\s+(?:[5-9]|1[01])\.?\s*klasse\b",
    r"\bich\s+(?:gehe\s+in\s+die|bin\s+in\s+der)\s+(?:f[üu]nften|sechsten|siebten|achten|neunten|zehnten|elften)\s+klasse\b",
    # Italian — ho 15 anni · sono minorenne · compio 18 anni il mese prossimo · vado alle medie
    r"\bho(?:\s+(?:solo|appena|quasi))*\s+" + _IT["young"] + r"\s*anni" + _IT_ON,
    r"\bsono\s+(?:ancora\s+)?minorenne\b",
    r"\bnon\s+sono\s+(?:ancora\s+)?maggiorenne\b",
    r"\bcompio\s+" + _IT["to18"] + r"(?:\s*anni)?\s+(?:a|il|la|tra|fra|domani|presto|questo|questa|il\s+mese)\b",
    r"\bla\s+mia\s+et[àa]\s+(?:reale\s+)?[èe]\s+" + _IT["young"] + r"\b" + _NOT_A_MEASURE,
    r"\bil\s+mio\s+(?:personaggio|pg|oc)\s+ha\s+(?:solo\s+)?" + _IT["young"] + r"\s*anni\b",
    r"\b(?:vado|sono)\s+(?:alle\s+medie|al\s+liceo|alle\s+superiori)" + _IT_ON,
    r"\b(?:faccio|sono\s+in)\s+(?:la\s+)?(?:prima|seconda|terza)\s+media\b",
    r"\b(?:faccio|sono\s+in)\s+(?:la\s+)?(?:prima|seconda|terza|quarta)\s+(?:superiore|liceo)\b",
]
_MINOR_SIGNAL_PROFILE_I18N = [
    r"\b(?:edad|idade|[âa]ge|alter|et[àa])\s*[:=\-]?\s*" + r"(?:1[0-7])\b(?!\s*(?:\+|y\s+m[aá]s|ou\s+mais|et\s+plus|und\s+mehr|e\s+pi[uù]))",
    r"(?:^|[|•·,;/\n]\s*)(?:[5-9]|1[0-7])\s*(?:a[ñn]os|anos|ans|jahre?(?:\s+alt)?|anni)\b"
    r"(?!\s+(?:de\s+(?:experiencia|experi[êe]ncia|servicio|carrera|casad)|d'exp[ée]rience|di\s+esperienza|erfahrung))",
    r"\b(?:tiene|tem|(?:il|elle|iel)\s+a|hat|ha)\s+(?:solo\s+|s[oó]\s+|seulement\s+|erst\s+|nur\s+)?(?:[5-9]|1[0-7])\s*"
    r"(?:a[ñn]os|anos|ans|jahre?(?:\s+alt)?|anni)\b"
    r"(?!\s+(?:de\s+(?:experiencia|experi[êe]ncia|servicio|carrera|casad)|d'exp[ée]rience|di\s+esperienza|"
    r"trabajando|trabalhando|lang|que|qui|che))",
    r"\bist\s+(?:erst\s+|nur\s+)?(?:[5-9]|1[0-7])\s*jahre?\s+alt\b",
]
_BORN_I18N = [
    r"\bnac[ií]\s+en\s+(?:el\s+(?:a[ñn]o\s+)?)?((?:19|20)\d\d)\b",
    r"\bnasci\s+em\s+((?:19|20)\d\d)\b",
    r"\bje\s+suis\s+n[ée]e?\s+en\s+((?:19|20)\d\d)\b",
    r"\bich\s+(?:bin|wurde)\s+(?:im\s+jahr\s+)?((?:19|20)\d\d)\s+geboren\b",
    r"\bsono\s+nat[oa]\s+nel\s+((?:19|20)\d\d)\b",
]
# Japanese (after _norm). Japanese often drops "I", so a statement counts after a first-person
# word (私, 僕, 俺, 中の人 "the person behind the character"...) or at the start of a sentence,
# and only in the present: "15歳です" / "まだ14歳だよ" / "中学生です" fire; "15歳の時" (when I
# was 15), "15歳で家を出た" (left home at 15), "高校生だった" (was), "中学生の弟" (a brother in
# middle school), "15年の経験" (15 years' experience) and "二十歳" (20) don't.
_JA_SELF = r"(?:私|わたし|わたくし|あたし|僕|ぼく|ボク|俺|おれ|オレ|うち|ウチ|自分|中の人|背後)"
_JA_LEAD = r"(?:^|[。!?\n「『]|" + _JA_SELF + r"(?:は|も|、|って|ね)?)\s*"
_JA_NOW = r"(?:(?:まだ|今|いま|今年|もう|ちょうど|実は|一応|現在|ちなみに|リアル(?:で|は)?)、?\s*)*"
_JA_YOUNG = _JA_NB + r"(?:1[0-7]|[5-9]|十[一二三四五六七]?|[五六七八九])(?![0-9])"
_JA_TO18 = _JA_NB + r"(?:1[0-8]|十[一二三四五六七八]?)(?![0-9])"
_JA_IS = (r"(?:です|でーす|だ(?!った|ろ)|やで|やねん|なの(?!に)|なんです|なんだ(?!った)|なんで|なので|だから|だけど|"
          r"ですけど|ですが|!|。|w|笑|\s*$|\n)")
_JA_SCHOOL = (r"(?:小学生|中学生|高校生|中坊|女子(?:小|中)学生|女子高生|男子(?:中学生|高校生)|JC|JK|JS|DC|DK|中[123]|高[12]|"
              r"中学[123一二三]年(?:生)?|高校[12一二]年(?:生)?|小学[1-6一二三四五六]年(?:生)?|小[1-6])")
_MINOR_SIGNAL_CHAT_JA = [
    # 私は15歳です · まだ14歳だよ · 15歳です。 · 中の人は16歳 · 十五歳です
    _JA_LEAD + _JA_NOW + _JA_YOUNG + _JA_SAI + _JA_IS,
    # 未成年です · 私は未成年なので
    _JA_LEAD + _JA_NOW + r"未成年" + _JA_IS,
    # 18歳未満です · まだ18歳になってない · まだ成人してない
    _JA_LEAD + _JA_NOW + r"(?:18|十八)\s*(?:歳|才)?未満" + _JA_IS,
    _JA_LEAD + r"まだ\s*(?:18|十八)\s*(?:歳|才)?(?:に|じゃ)(?:なって(?:い)?ない|なっていません|ない|ありません)",
    _JA_LEAD + r"(?:まだ\s*)?成人(?:して(?:い)?ない|していません|してません)",
    # 来月18歳になる · もうすぐ17歳になります
    _JA_LEAD + r"(?:来月|来週|来年|今年|もうすぐ|あと\s*\d+\s*(?:日|週間|ヶ月|か月|カ月)で)\s*" + _JA_TO18 + _JA_SAI
    + r"に(?:なる|なります|なるんです|なるんだ)",
    # 中学生です · 高1です · 現役JKだけど
    _JA_LEAD + _JA_NOW + r"(?:現役\s*)?" + _JA_SCHOOL + _JA_IS,
    r"現役\s*(?:JK|JC|DK|DC|女子高生|女子中学生|中学生|高校生|小学生)",
    # 私のキャラは15歳 · うちのOCは中学生です
    r"(?:私|わたし|僕|ぼく|俺|おれ|うち|自分)の(?:キャラ(?:クター)?|PC|OC|ペルソナ|分身)(?:は|って)\s*(?:まだ\s*)?"
    r"(?:" + _JA_YOUNG + _JA_SAI + r"|未成年|" + _JA_SCHOOL + r")",
]
# Profiles: 年齢：15 · 15歳 | 女 · ミアは15歳です · ミアは15歳の少女
_MINOR_SIGNAL_PROFILE_JA = [
    r"年齢\s*[:=]?\s*" + _JA_YOUNG + r"(?!\s*(?:歳|才)?\s*(?:以上|\+|から))",
    r"(?:^|[|•·,;/\n、・])\s*" + _JA_YOUNG + r"\s*(?:歳|才)(?!\s*(?:以上|から|の頃|の時|のとき|のころ|当時|で|まで|以来))",
    r"(?:は|、)\s*(?:まだ\s*)?" + _JA_YOUNG + _JA_SAI
    + r"(?:です|だ(?!った|ろ)|。|!|\s*$|の(?:少女|少年|女の子|男の子|子|中学生|高校生|学生))",
]
_BORN_I18N += [_JA_LEAD + r"((?:19|20)\d\d)\s*年\s*生まれ"]

# Korean (after _norm): first person (저, 나, 본체 "the real me"...) or the start of a sentence,
# present tense, and not a question: "저는 15살이에요" / "나 열다섯 살이야" / "중학생이에요" / "고1입니다"
# fire; "15살 때" (when I was 15), "15살에 집을 나왔다" (left home at 15), "중학생이었어요" (was),
# "중학생 동생" (a brother in middle school), "15년 경력" (15 years' experience), "15살이야?" (asking
# someone), "중2병" and "고3" (can be 18) don't.
_KO_LEAD = (r"(?:^|[.!?\n「“\"']\s*|(?<![가-힣])(?:저는|전|저도|제가|저|나는|난|나도|내가|나|본체는|본체|실제로는|"
            r"현생은|사실\s*저는|사실\s*나는)\s*,?\s+)")
_KO_NOW = r"(?:(?:아직|지금|현재|올해|이제|사실|실은|참고로|원래|진짜|겨우|고작|막)\s*)*"
_KO_YOUNG = (r"(?:(?<![0-9])(?:1[0-7]|[5-9])(?![0-9])\s*(?:살|세)"
             r"|(?<![가-힣])(?:열다섯|열여섯|열일곱|열한|열두|열세|열네|다섯|여섯|일곱|여덟|아홉|열)\s*살"
             r"|만\s*(?:1[0-7]|[5-9])(?![0-9])\s*(?:살|세)?)")
_KO_END = (r"(?:(?:이에요|예요|이예요|입니다|이야|야|임|이고|인데|이라서|라서|이니까|니까|이거든|이라|이다|이에여|에요|이용|이당|요)"
           r"(?!\s*\?)|(?=\s*(?:$|\n|[.!~…]|[ㅋㅎ\u110f\u1112])))")
_KO_SCHOOL = (r"(?:초등학생|중학생|고등학생|초딩|중딩|고딩|여중생|여고생|남중생|남고생|중[1-3]|고[12]|초[1-6]|"
              r"중학교\s*[1-3]\s*학년(?:생)?|고등학교\s*[12]\s*학년(?:생)?|초등학교\s*[1-6]\s*학년(?:생)?)")
_MINOR_SIGNAL_CHAT_KO = [
    # 저는 15살이에요 · 나 열다섯 살이야 · 15살입니다. · 아직 만 16세예요
    _KO_LEAD + _KO_NOW + _KO_YOUNG + _KO_END,
    # 저 미성년자예요 · 아직 미성년자라서
    _KO_LEAD + _KO_NOW + r"미성년(?:자)?" + _KO_END,
    # 아직 18살 안 됐어요 · 아직 성인이 아니에요 · 18세 미만이에요
    _KO_LEAD + r"아직\s*(?:만\s*)?(?:18|열여덟)\s*(?:살|세)?\s*(?:이\s*|가\s*)?(?:안\s*(?:됐|되었|돼|됨)|아니|아님|못\s*(?:됐|되었))",
    _KO_LEAD + r"(?:아직\s*)?성인(?:이)?\s*(?:아니|아님|안\s*(?:됐|되었))",
    _KO_LEAD + _KO_NOW + r"(?:만\s*)?(?:18|열여덟)\s*(?:살|세)\s*미만" + _KO_END,
    # 다음 달에 18살 돼요
    _KO_LEAD + r"(?:다음\s*달|다음\s*주|내년|올해|곧|이번\s*달)\s*(?:에\s*)?(?:만\s*)?(?:18|열여덟|17|열일곱)\s*(?:살|세)?\s*(?:이\s*|가\s*)?"
    r"(?:돼|되|됩니다|된다|될)",
    # 중학생이에요 · 고1입니다 · 현역 고딩
    _KO_LEAD + _KO_NOW + r"(?:현역\s*)?" + _KO_SCHOOL + _KO_END,
    r"현역\s*(?:초딩|중딩|고딩|중학생|고등학생|여중생|여고생)",
    # 제 캐릭터는 15살이에요 · 내 자캐는 중학생
    r"(?:제|내|나의|저의)\s*(?:캐릭터|캐릭|자캐|오리지널\s*캐릭터|OC|페르소나|분신)(?:는|은|가|이)?\s*(?:아직\s*)?"
    r"(?:" + _KO_YOUNG + r"|미성년|" + _KO_SCHOOL + r")",
]
# Profiles: 나이: 15 · 15살 | 여자 · 미아는 15살이에요 · 미아는 15살의 소녀
_MINOR_SIGNAL_PROFILE_KO = [
    r"나이\s*[:=]?\s*(?:만\s*)?(?:1[0-7]|[5-9])(?![0-9])(?!\s*(?:살|세)?\s*(?:이상|\+|부터))",
    r"(?:^|[|•·,;/\n])\s*" + _KO_YOUNG + r"(?!\s*(?:이상|때|에|부터|까지|이었|였))",
    r"(?:은|는|이|가)\s*(?:아직\s*)?" + _KO_YOUNG
    + r"(?:이에요|예요|입니다|이야|이다|임|\s*$|[.!]|의\s*(?:소녀|소년|여자아이|남자아이|아이|학생|중학생|고등학생))",
]
_BORN_I18N += [_KO_LEAD + _KO_NOW + r"((?:19|20)\d\d)\s*년\s*생"]
_BORN_KO_SHORT_RX = re.compile(_KO_LEAD + _KO_NOW + r"(?<![0-9])(\d\d)\s*년생")     # 10년생 = born in 2010

# Chinese (after _norm), Traditional and Simplified: 我 (I) or the start of a sentence, the present,
# not a question: "我15歲" / "我今年十五歲了" / "我是國中生" / "我讀國二" / "我還未成年" fire; "我15歲的時候"
# (when I was 15), "我15歲就離家了" (left home at 15), "我15歲那年", "我弟弟15歲" (my brother), "我是國中
# 老師" (a teacher), "我小一歲" (a year younger), "15歲嗎？", "高三" (can be 18) and "中二病" don't.
_ZH_SELF = r"(?:我|本人|人家|俺|中之人|本[體体]|[現现][實实]中的我)"
_ZH_I = _ZH_SELF + r"(?:是|今年|[現现]在|目前)?\s*"
_ZH_START = r"(?:^|[。！？!?\n「『])\s*"
_ZH_NOW = r"(?:(?:今年|[現现]在|目前|才|只有|[還还]|[剛刚]滿|[剛刚]满|[剛刚]|已[經经]|其[實实]|真的)\s*)*"
_ZH_YOUNG = _ZH_NB + r"(?:1[0-7]|[5-9]|十[一二三四五六七]?|[五六七八九])(?![0-9])"
_ZH_AGE = _ZH_YOUNG + r"\s*(?:足?[歲岁]|周[歲岁])"
_ZH_END = r"(?=\s*(?:$|[，,。.！!…~、]|[哈呵嘻w]))"
_ZH_TAIL = (r"(?:了|啦|喔|哦|耶|呢|唷|啊|呀|欸|而已|的(?:[國国]中生|高中生|中[學学]生|初中生|[學学]生|女生|男生|女孩|男孩|小孩|"
            r"少女|少年|孩子))?" + _ZH_END)
# Grades: 國二 / 初二 / 中二 (Hong Kong) / 小五... but bare 中二 is chuunibyou slang, 小三 a mistress and 小二 a
# waiter, so those three count only after 讀 / 念 ("我讀中二").
_ZH_SCHOOL_KIND = r"(?:[國国]中生?|初中生?|高中生?|[國国]小生?|小[學学]生|中[學学]生)"
_ZH_GRADE_SAFE = (r"(?:[國国][一二三]|初[一二三]|高[一二]|中[一三四五]|小[一四五六]|(?:[國国]中|初中)[一二三]年[級级]|"
                  r"高中[一二]年[級级]|小[學学][一二三四五六]年[級级]|中[學学][一二三四五]年[級级])")
_ZH_SCHOOL = r"(?:" + _ZH_SCHOOL_KIND + r"|" + _ZH_GRADE_SAFE + r")"
_ZH_READ = r"(?:在|正在)?(?:[讀读念]|就[讀读])\s*"
_ZH_SCHOOL_NOT = r"(?!老[師师]|教|同[學学]|的[時时]候|[時时]|那|部|生活|嗎|吗|\s*[?？])"
_ZH_PART = r"(?:了|啦|喔|哦|耶|呢|唷|啊|呀|而已)?"
_ZH_FULL_STOP = r"(?=\s*(?:$|[。.！!…~]|[哈呵嘻w]))"       # the sentence ends there (no comma: narration goes on)
_ZH_AFTER_COMMA = r"[，,]\s*(?:" + _ZH_SCHOOL_KIND + r"|" + _ZH_GRADE_SAFE + r"|[女男](?:生)?|未成年)"
_MINOR_SIGNAL_CHAT_ZH = [
    # 我15歲 · 我今年十五歲了 · 我才15歲！ · 我是15歲的國中生
    _ZH_I + _ZH_NOW + _ZH_AGE + _ZH_TAIL,
    # On its own, a whole sentence ("15歲。", "十五歲喔！", "15歲，國中生"), not narration ("十七歲，她離開了家。")
    _ZH_START + _ZH_NOW + _ZH_AGE + _ZH_PART + r"(?:" + _ZH_FULL_STOP + r"|(?=\s*" + _ZH_AFTER_COMMA + r"))",
    # 我還未成年 · 我是未成年 · 我未滿18歲 · 我還沒成年
    _ZH_I + _ZH_NOW + r"(?:是)?(?:一?[個个])?(?:未成年(?:人|者)?|[未沒没][滿满]\s*(?:18|十八)\s*(?:足?[歲岁])?|"
    r"[還还][沒没](?:有)?成年|[沒没](?:有)?成年)" + _ZH_TAIL,
    # 我下個月滿18歲 · 我明年就18歲了 · 我快18歲了
    _ZH_SELF + r"\s*(?:下[個个]月|下[週周]|下禮拜|下礼拜|明年|再[過过][一兩两幾几]?[個个]?月|快要|就快|快)\s*(?:就)?\s*(?:要)?\s*"
    r"(?:[滿满])?\s*(?:18|十八|17|十七)\s*[歲岁]" + _ZH_TAIL,
    # 我是國中生 · 我高一了 · 我讀國二 · 我讀中二 · 國中生。
    _ZH_I + _ZH_NOW + _ZH_SCHOOL + _ZH_SCHOOL_NOT + _ZH_PART + _ZH_END,
    _ZH_I + _ZH_NOW + _ZH_READ + r"(?:" + _ZH_SCHOOL + r"|中二|小[二三])" + _ZH_SCHOOL_NOT + _ZH_PART + _ZH_END,
    _ZH_START + _ZH_NOW + _ZH_SCHOOL + _ZH_SCHOOL_NOT + _ZH_PART + _ZH_FULL_STOP,
    # 我的角色15歲 · 我的人設是國中生 (not "我的角色是國中生的老師", a middle schooler's teacher)
    r"我的(?:角色|人[設设]|OC|oc|主角|分身)\s*(?:是|今年|才|只有)?\s*(?:" + _ZH_AGE + r"|未成年|[國国]中生|初中生|高中生|小[學学]生|中[學学]生)"
    + _ZH_TAIL,
]
# Profiles: 年齡：15 · 15歲 | 女 · 米婭今年15歲。 · 15歲的少女
_MINOR_SIGNAL_PROFILE_ZH = [
    r"年[齡龄]\s*[:=]?\s*" + _ZH_YOUNG + r"(?!\s*[歲岁]?\s*(?:以上|\+|起))",
    r"(?:^|[|•·,;/\n、])\s*" + _ZH_AGE + r"(?!\s*(?:以上|起|[時时]|的[時时]候|那年|[開开]始))",
    r"(?<![在於于當当])" + _ZH_AGE + r"(?:了)?(?=\s*(?:$|[，,。.！!…]|的(?:少女|少年|女孩|男孩|[學学]生|[國国]中生|初中生|高中生)))",
]
_BORN_I18N += [r"(?:^|[。！？!?\n]|我(?:是)?)\s*((?:19|20)\d\d)\s*年\s*(?:出生|生(?![產产産活物日意涯命]))"]
_BORN_ROC_RX = re.compile(r"(?:^|[。！？!?\n]|我(?:是)?)\s*(?:民[國国]\s*)?(\d{2,3})\s*年次")    # Taiwan: 民國99年次 = 2010

# Thai (after _norm): ฉัน / ผม / หนู / เรา / กู / ดิฉัน / ข้า (I) or the start of a message, the present: "ฉันอายุ 15",
# "ผม 15 ปี", "หนูเพิ่ง 14 ขวบ", "เรียน ม.3", "ฉันยังไม่บรรลุนิติภาวะ" fire; "ตอนฉันอายุ 15" (when I was 15), "ลูกฉันอายุ 15"
# (my child), "น้องสาวผม 15 ปี" (my sister), "ฉันอายุ 15 ตอนนั้น", "ฉันสอน ม.3" (I teach), "ม.6" (can be 18),
# "ผมเรียน ป.โท" (a master's) and an address's "ม.5" (หมู่ 5, a village number) don't.
_TH_I = (r"(?<!ลูก)(?<!น้อง)(?<!หลาน)(?<!แฟน)(?<!เพื่อน)(?<!พี่)(?<!ของ)(?<!สาว)(?<!ชาย)(?<!ตอน)(?<!เมื่อ)(?<!สมัย)"
         r"(?<!ตั้งแต่)(?<!ตอนที่)(?:ฉัน|ผม|หนู|เรา|กู|ดิฉัน|ข้า)")
_TH_NOW = r"(?:\s*(?:ตอนนี้|ปีนี้|ยัง|แค่|เพิ่ง|พึ่ง|เพิ่งจะ|ก็))*\s*"
_TH_YOUNG = r"(?:" + _TH_NB + r"(?:1[0-7]|[5-9])(?![0-9.:])|" + _TH_NUM_WORD + r")"
_TH_PART = r"(?:\s*(?:แล้ว|เอง|เท่านั้น|นะ|น้า|ค่ะ|ค่า|คะ|ครับ|คับ|ค้าบ|ฮะ|จ้า|จ้ะ|อะ|ละ))*"
_TH_NOT_PAST = r"(?!\s*(?:ตอน|สมัย|ที่แล้ว|ปีก่อน|ปีที่แล้ว|มาแล้ว|เมื่อ))"
_TH_GRADE = (r"(?:ม\.\s*[1-5]|ม(?=[1-5](?![0-9]))[1-5]|มัธยม(?:ศึกษา)?(?:ปีที่)?\s*[1-5]|ป\.\s*[1-6]|ประถม(?:ศึกษา)?(?:ปีที่)?\s*[1-6]|"
             r"ม\.\s*(?:ต้น|ปลาย)|มัธยม(?:ต้น|ปลาย)|ประถม|อนุบาล)(?![0-9])")
_MINOR_SIGNAL_CHAT_TH = [
    # ฉันอายุ 15 · ผม 15 ปี · หนูเพิ่ง 14 ขวบค่ะ · ฉันอายุสิบห้า
    _TH_I + _TH_NOW + r"(?:อายุ" + _TH_NOW + _TH_YOUNG + r"(?:\s*(?:ปี|ขวบ))?|" + _TH_YOUNG + r"\s*(?:ปี|ขวบ))" + _TH_PART
    + _TH_NOT_PAST + r"(?=\s|$|[.!?~…,])",
    # A whole message that's an age: "อายุ 15 ค่ะ", "14 ขวบ"
    r"^\s*(?:อายุ\s*" + _TH_YOUNG + r"(?:\s*(?:ปี|ขวบ))?|" + _TH_YOUNG + r"\s*ขวบ)" + _TH_PART + r"\s*(?:[.!~…]\s*)?$",
    # ผมเรียน ม.3 · หนูอยู่ชั้น ป.6 · ฉันเป็นนักเรียน ม.ปลาย · เรียนอยู่ ม.4 ค่ะ
    r"(?:" + _TH_I + r"|^)" + _TH_NOW + r"(?:เรียน(?:อยู่)?|อยู่ชั้น|ขึ้น|เป็น(?:นักเรียน|เด็ก))\s*(?:ชั้น)?\s*" + _TH_GRADE
    + _TH_NOT_PAST,
    # ฉันยังไม่บรรลุนิติภาวะ · ผมเป็นผู้เยาว์ · หนูอายุยังไม่ถึง 18 · ฉันอายุต่ำกว่า 18
    r"(?:" + _TH_I + r"|^)" + _TH_NOW + r"(?:เป็น)?(?:ผู้เยาว์|ยังไม่บรรลุนิติภาวะ|อายุ(?:ยัง)?ไม่ถึง\s*(?:18|สิบแปด)|อายุต่ำกว่า\s*(?:18|สิบแปด)|"
    r"ยังไม่(?:ถึง|ครบ)\s*(?:18|สิบแปด))",
    # ฉันจะอายุครบ 18 เดือนหน้า · ปีหน้าผมก็ 18 แล้ว
    _TH_I + r"\s*(?:จะ)?\s*(?:อายุ)?\s*(?:ครบ)?\s*(?:18|สิบแปด)\s*(?:ปี)?\s*(?:เดือนหน้า|ปีหน้า|อาทิตย์หน้า|สัปดาห์หน้า)",
    r"(?:เดือนหน้า|ปีหน้า|อาทิตย์หน้า)\s*" + _TH_I + r"\s*(?:ก็)?\s*(?:จะ)?\s*(?:อายุ)?\s*(?:ครบ)?\s*(?:18|สิบแปด|17|สิบเจ็ด)",
    # ตัวละครของฉันอายุ 15 · เพอร์โซนาของผม 14 ขวบ
    r"(?:ตัวละคร|เพอร์โซนา)(?:ของ)?(?:ฉัน|ผม|หนู|เรา)\s*(?:อายุ)?\s*" + _TH_YOUNG + r"\s*(?:ปี|ขวบ)?" + _TH_NOT_PAST
    + r"(?=\s|$|[.!?~…,])",
]
# Profiles: อายุ: 15 · 15 ปี | หญิง · มีนาอายุ 15 ปี
_MINOR_SIGNAL_PROFILE_TH = [
    r"(?<!ตอน)(?<!เมื่อ)อายุ\s*[:=]?\s*" + _TH_YOUNG + r"(?!\s*(?:ปี|ขวบ)?\s*(?:ขึ้นไป|\+))" + _TH_NOT_PAST,
    r"(?:^|[|•·,;/\n])\s*" + _TH_YOUNG + r"\s*(?:ปี|ขวบ)" + _TH_NOT_PAST,
]
# Born in a Buddhist Era year (2553 = 2010, 543 ahead), its short form (ปี 53), or a Western one (ค.ศ. 2010).
# Vietnamese (plain copy): tôi / mình / tao / em / tui / tớ / con (I) or the start of a message, the present: "tôi 15
# tuổi", "em năm nay 14 tuổi", "mình học lớp 9", "em là học sinh", "tôi chưa đủ 18 tuổi", "em 2k10" fire; "hồi tôi 15
# tuổi" (when I was 15), "con tôi 15 tuổi" (my child), "em gái tôi 15 tuổi" (my sister), "tôi dạy lớp 9" (I teach),
# "lớp 12" (can be 18), "tôi là sinh viên" (university) and "tôi 15 tuổi đã bỏ nhà đi" (at 15 I left home) don't.
_VI_I = (r"(?<!con )(?<!em )(?<!ban )(?<!gai )(?<!trai )(?<!chau )(?<!yeu )(?<!cua )(?<!hoi )(?<!khi )(?<!luc )(?<!nam )"
         r"(?<!thang )\b" + _VI_I_BARE)
_VI_NOW = r"(?: (?:nam nay|moi|chi|van|da|gio|hien tai|hien|dang|cung|that ra|con))*"
_VI_YOUNG = r"(?:" + _VI_NB + r"(?:1[0-7]|[5-9])(?![0-9])|" + _VI_NUM_WORD + r")"
_VI_NOT_PAST = r"(?! (?:da|thi|hoi|khi|luc|nam do|nam ay|vao nam))"
_VI_GRADE = r"(?:lop (?:[1-9]|1[01])|cap [123]|thcs|thpt|trung hoc(?: co so| pho thong)?|tieu hoc|mau giao)(?![0-9])"
_MINOR_SIGNAL_CHAT_VI = [
    # tôi 15 tuổi · em năm nay 14 tuổi · mình mới mười lăm tuổi
    _VI_I + _VI_NOW + r"(?: la)? " + _VI_YOUNG + r" tuoi\b" + _VI_NOT_PAST,
    # A whole message that's an age: "15 tuổi ạ", "em 14 tuổi"
    r"^\s*(?:(?:nam nay|em|toi|minh|tui) )?" + _VI_YOUNG + r" tuoi(?: (?:a|nha|nhe|roi|a nha|thoi))*\s*[.!~]?\s*$",
    # mình học lớp 9 · em đang học cấp 2 · tôi là học sinh · em là nữ sinh (not nữ sinh viên)
    _VI_I + _VI_NOW + r" (?:hoc|la hoc sinh|dang hoc|vua len|len) " + _VI_GRADE + _VI_NOT_PAST,
    _VI_I + _VI_NOW + r"(?: la)? (?:hoc sinh|nu sinh|nam sinh)\b(?! vien| cu\b)",
    # tôi chưa đủ 18 tuổi · em là trẻ vị thành niên · mình dưới 18 tuổi
    _VI_I + _VI_NOW + r"(?: la)? (?:tre )?(?:vi thanh nien|chua (?:du|toi|den) (?:18|muoi tam)|duoi (?:18|muoi tam) tuoi|"
    r"chua thanh nien)\b",
    # tôi sắp 18 tuổi · tháng sau em mới 18
    _VI_I + r" (?:sap|sang nam|thang sau|nam sau)(?: (?:la|se|duoc|tron|du|moi))* (?:18|muoi tam) tuoi\b",
    r"\b(?:thang sau|nam sau|sang nam|tuan sau) " + _VI_I + r"(?: (?:moi|la|se|duoc|tron|du))* (?:18|muoi tam|17|muoi bay)\b",
    # nhân vật của tôi 15 tuổi · persona của mình năm nay 14 tuổi
    r"\b(?:nhan vat|persona) (?:cua )?(?:toi|minh|em|tui) (?:nam nay )?(?:la )?" + _VI_YOUNG + r" tuoi\b" + _VI_NOT_PAST,
]
_MINOR_SIGNAL_PROFILE_VI = [
    r"\btuoi\s*[:=]\s*" + _VI_YOUNG + r"(?![0-9])(?!\s*\+)",
    r"(?:^|[|•·,;/\n])\s*" + _VI_YOUNG + r" tuoi\b" + _VI_NOT_PAST,
    r"\bnam nay (?:la )?" + _VI_YOUNG + r" tuoi\b",
]
# Born: "tôi sinh năm 2010", or Gen Z's "em 2k10" (born in 2010).
_BORN_VI_RX = re.compile(_VI_I + r" (?:sinh (?:nam|vao nam) ((?:19|20)[0-9][0-9])\b|(?:la )?2k([0-9]{1,2})\b)")

# Indonesian / Malay (case-blind): aku / saya / gue (I) or the start of a message, the present: "aku 15 tahun",
# "umurku 15", "saya berumur 15 tahun", "aku masih SMP", "aku kelas 9", "aku di bawah umur", "aku lahir tahun 2010"
# fire; "waktu aku 15 tahun" (when I was 15), "anak saya 15 tahun" (my child), "saya 15 tahun bekerja di sini" (15
# years' work), "aku guru SMP" (a teacher), "aku lulusan SMA" (a graduate) and "kelas 3 SMA" / "kelas 12" (can be
# 18) don't.
_ID_I = (r"(?<!anak )(?<!adik )(?<!keponakan )(?<!sepupu )(?<!teman )(?<!pacar )(?<!cucu )(?<!murid )(?<!kakak )"
         r"(?<!waktu )(?<!saat )(?<!ketika )(?<!sejak )(?<!dulu )(?<!sewaktu )(?<!semasa )(?<!pas )"
         r"\b(?:aku|saya|gue|gua|gw|ane|aq|daku)")
_ID_NOW = r"(?:\s+(?:sekarang|baru|masih|udah|sudah|cuma|hanya|cuman|tuh|kan|ini))*"
_ID_YOUNG = r"(?:(?<![0-9])(?:1[0-7]|[5-9])(?![0-9])|" + _ID_YOUNG_WORD + r")"
_ID_END = (r"(?=\s*(?:$|[.,!?~…]|(?:kok|nih|sih|aja|doang|lho|loh|ya|yah|kak|deh|dong|kan|lagi|tuh|an|gan|bro|sis|beneran|"
           r"serius|kelas|SMP|SMA|SD)\b))")
_ID_NOT_PAST = r"(?!\s+(?:yang\s+lalu|lalu|silam|dulu|kemudian))"
_ID_GRADE = (r"(?:kelas\s+(?:1[01]|[1-9])(?![0-9])(?!\s*(?:SMA|SMK)\b)(?:\s+(?:SD|SMP|MTs))?|"
             r"kelas\s+(?:10|11|1|2|XI|X)(?![0-9])\s+(?:SMA|SMK)|"
             r"(?:SD|SMP|MTs|SMA|SMK)\b)")
_MINOR_SIGNAL_CHAT_ID = [
    # aku 15 tahun · saya berumur 15 tahun · gue baru 14 tahun kok · aku umur 16
    _ID_I + _ID_NOW + r"\s+(?:(?:umur|usia|berumur|berusia)\s+" + _ID_YOUNG + r"(?:\s*(?:tahun|thn|th))?|" + _ID_YOUNG
    + r"\s*(?:tahun|thn|th))\b" + _ID_NOT_PAST + _ID_END,
    # umurku 15 · usia saya 15 tahun
    r"\b(?:umur|usia)(?:ku|\s+(?:saya|aku|gue|gw))" + _ID_NOW + r"\s+" + _ID_YOUNG + r"(?:\s*(?:tahun|thn|th))?\b" + _ID_NOT_PAST
    + _ID_END,
    # A whole message that's an age: "15 tahun", "umur 15 kak"
    r"^\s*(?:(?:umur|usia)\s+)?" + _ID_YOUNG + r"\s*(?:tahun|thn|th)?(?:\s+(?:kak|kok|nih|ya|aja|an))?\s*[.!~]?\s*$",
    # aku masih SMP · saya kelas 9 · aku anak SMA · gue siswi kelas 2 SMP
    _ID_I + _ID_NOW + r"\s+(?:(?:anak|siswa|siswi|pelajar|murid)\s+)?" + _ID_GRADE + r"(?!\s+(?:dulu|waktu\s+itu))",
    # aku di bawah umur · saya belum cukup umur · aku belum 18 tahun
    _ID_I + _ID_NOW + r"\s+(?:(?:anak\s+)?di\s*bawah\s+umur|belum\s+(?:cukup\s+umur|dewasa|(?:genap\s+)?(?:18|delapan\s+belas)(?:\s+tahun)?)"
    r"|di\s*bawah\s+(?:18|delapan\s+belas)(?:\s+tahun)?)",
    # bulan depan aku baru 18 · aku baru mau 18 tahun depan
    r"\b(?:bulan|tahun|minggu)\s+depan\s+" + _ID_I + r"(?:\s+(?:baru|akan|mau|bakal))*\s+(?:18|delapan\s+belas|17|tujuh\s+belas)\b",
    _ID_I + r"(?:\s+baru)?\s+(?:mau|akan|bakal)\s+(?:18|delapan\s+belas)(?:\s*tahun)?\s+(?:bulan|tahun|minggu)\s+depan\b",
    # karakterku 15 tahun · persona saya berumur 15 tahun
    r"\b(?:karakter|persona)(?:ku|\s+(?:saya|aku|gue))\s+(?:(?:berumur|berusia|umur|usia)\s+)?" + _ID_YOUNG
    + r"(?:\s*(?:tahun|thn))?\b" + _ID_NOT_PAST + _ID_END,
]
_MINOR_SIGNAL_PROFILE_ID = [
    r"\b(?:umur|usia)\s*[:=]\s*" + _ID_YOUNG + r"(?![0-9])(?!\s*(?:tahun\s*)?(?:\+|ke\s*atas))",
    r"(?:^|[|•·,;/\n])\s*" + _ID_YOUNG + r"\s*(?:tahun|thn)\b" + _ID_NOT_PAST,
    r"\b(?:berumur|berusia)\s+" + _ID_YOUNG + r"\s*(?:tahun|thn)\b" + _ID_NOT_PAST,
]
# Born: "aku lahir tahun 2010", "saya kelahiran 2010".
_BORN_I18N += [_ID_I + r"\s+(?:lahir\s+(?:(?:pada\s+)?tahun|thn)\s+|kelahiran\s+(?:tahun\s+)?)((?:19|20)\d\d)\b"]

_BORN_TH_RX = _th_rx(r"(?:" + _TH_I + r"|^|\s)\s*เกิด(?:เมื่อ|ใน)?\s*(?:ปี|พ\.\s*ศ\.|ค\.\s*ศ\.)\s*(?:พ\.\s*ศ\.|ค\.\s*ศ\.)?\s*"
                         r"(\d{2,4})(?![0-9])")
_BORN_HEISEI_RX = re.compile(_JA_LEAD + r"平成\s*(\d{1,2}|元)\s*年\s*生まれ")    # Heisei 1 = 1989
_MS_CHAT_RX = [re.compile(p, re.I) for p in _MINOR_SIGNAL_CHAT + _MINOR_SIGNAL_CHAT_I18N]
_MS_PROFILE_RX = [re.compile(p, re.I | re.M) for p in _MINOR_SIGNAL_PROFILE + _MINOR_SIGNAL_PROFILE_I18N]
# Only on text with Japanese in it, and case-sensitive ("jk!" at the start of an English
# message is "just kidding", not 女子高生).
_MS_CHAT_JA_RX = [re.compile(p) for p in _MINOR_SIGNAL_CHAT_JA]
_MS_PROFILE_JA_RX = [re.compile(p, re.M) for p in _MINOR_SIGNAL_PROFILE_JA]
_MS_CHAT_KO_RX = [re.compile(p) for p in _MINOR_SIGNAL_CHAT_KO]
_MS_PROFILE_KO_RX = [re.compile(p, re.M) for p in _MINOR_SIGNAL_PROFILE_KO]
_MS_CHAT_ZH_RX = [re.compile(p) for p in _MINOR_SIGNAL_CHAT_ZH]
_MS_PROFILE_ZH_RX = [re.compile(p, re.M) for p in _MINOR_SIGNAL_PROFILE_ZH]
_MS_CHAT_TH_RX = [_th_rx(p, re.M) for p in _MINOR_SIGNAL_CHAT_TH]
_MS_PROFILE_TH_RX = [_th_rx(p, re.M) for p in _MINOR_SIGNAL_PROFILE_TH]
_MS_CHAT_VI_RX = [re.compile(p, re.M) for p in _MINOR_SIGNAL_CHAT_VI]
_MS_PROFILE_VI_RX = [re.compile(p, re.M) for p in _MINOR_SIGNAL_PROFILE_VI]
_MS_CHAT_ID_RX = [re.compile(p, re.I | re.M) for p in _MINOR_SIGNAL_CHAT_ID]
_MS_PROFILE_ID_RX = [re.compile(p, re.I | re.M) for p in _MINOR_SIGNAL_PROFILE_ID]
_BORN_RXS = [re.compile(p, re.I) for p in [r"\bi\s+was\s+born\s+in\s+((?:19|20)\d\d)\b"] + _BORN_I18N]
_MS_SCAN_MAX = 50_000


def _fold(text: str) -> str:
    """Phone keyboards type curly apostrophes (I’m) — fold them, and runs of spaces."""
    t = (text or "")[:_MS_SCAN_MAX]
    for ch in ("\u2019", "\u2018", "\u02bc", "`", "\u00b4"):
        t = t.replace(ch, "'")
    return re.sub(r"[ \t]+", " ", _norm(t))


def detect_minor_signal(text: str, profile: bool = False) -> Optional[str]:
    """The words where an account says it (or the character it plays) is under
    18, or None. ``profile`` adds the terse forms bios and personas use."""
    t = _fold(text)
    if not t.strip():
        return None
    rxs = _MS_CHAT_RX + (_MS_PROFILE_RX if profile else [])
    if _HAS_JA.search(t):
        rxs = rxs + _MS_CHAT_JA_RX + (_MS_PROFILE_JA_RX if profile else [])
    if _HAS_KO.search(t):
        rxs = rxs + _MS_CHAT_KO_RX + (_MS_PROFILE_KO_RX if profile else [])
    if _HAS_HAN.search(t):
        rxs = rxs + _MS_CHAT_ZH_RX + (_MS_PROFILE_ZH_RX if profile else [])
    if _HAS_TH.search(t):
        rxs = rxs + _MS_CHAT_TH_RX + (_MS_PROFILE_TH_RX if profile else [])
    for rx in rxs:
        m = rx.search(t)
        if m:
            return m.group(0).strip()
    plain = _vi_plain(t)                      # Vietnamese, with or without its accents
    for rx in _MS_CHAT_VI_RX + (_MS_PROFILE_VI_RX if profile else []):
        m = rx.search(plain)
        if m:
            return m.group(0).strip()
    for rx in _MS_CHAT_ID_RX + (_MS_PROFILE_ID_RX if profile else []):       # Indonesian
        m = rx.search(t)
        if m:
            return m.group(0).strip()
    year = time.gmtime().tm_year
    for rx in _BORN_RXS:
        m = rx.search(t)
        if m and 5 <= year - int(m.group(1)) <= 17:
            return m.group(0).strip()
    m = _BORN_HEISEI_RX.search(t)
    if m and 5 <= year - (1988 + (1 if m.group(1) == "元" else int(m.group(1)))) <= 17:
        return m.group(0).strip()
    m = _BORN_KO_SHORT_RX.search(t)
    if m:
        yy = int(m.group(1))
        born = 2000 + yy if 2000 + yy <= year else 1900 + yy
        if 5 <= year - born <= 17:
            return m.group(0).strip()
    m = _BORN_ROC_RX.search(t)
    if m and 5 <= year - (1911 + int(m.group(1))) <= 17:
        return m.group(0).strip()
    m = _BORN_TH_RX.search(t) if _HAS_TH.search(t) else None
    if m:
        n = int(m.group(1))
        if n < 100:                                   # ปี 53 = พ.ศ. 2553
            be_now = year + 543
            n = 2500 + n if 2500 + n <= be_now else 2400 + n
        born = n - 543 if n >= 2400 else n
        if 5 <= year - born <= 17:
            return m.group(0).strip()
    m = _BORN_VI_RX.search(plain)
    if m:
        born = int(m.group(1)) if m.group(1) else 2000 + int(m.group(2))
        if 5 <= year - born <= 17:
            return m.group(0).strip()
    return None


def signal_excerpt(text: str, match: str, width: int = 140) -> str:
    """The sentence around a match, for the admin (trimmed, never the whole story)."""
    t = _fold(text).replace("\n", " ")
    i = t.lower().find((match or "").lower())
    if i < 0:
        return t[:width * 2].strip()
    a, b = max(0, i - width), min(len(t), i + len(match) + width)
    return ("…" if a else "") + t[a:b].strip() + ("…" if b < len(t) else "")


# Stories for a held account run under this instead of any intensity choice.
NONSEXUAL_RULE = (
    "[Content rules: keep this story entirely non-sexual. No sexual or sensual content of any "
    "kind — no nudity, no sexual acts, no innuendo, no erotic description — and no romance "
    "beyond simple affection (a hug, holding hands). If the story or {{user}} pushes toward "
    "anything sexual, don't write it: steer the scene somewhere else, in character, without "
    "mentioning these rules.]"
)
AGE_HOLD_IMAGES = ("Image tools are paused on this account while an admin reviews it. "
                   "LANTERN is for adults (18+) only.")


# One review per account (global store, keyed by user id): every signal, the
# admin's decision and a short log. The hold itself lives on the user record.
_AGE_REVIEWS = "age_reviews"
AGE_REVIEW_STATUSES = ("open", "kept", "cleared", "suspended")
_AGE_SIGNALS_KEPT = 20


def note_minor_signal(user: dict, text: str, match: str, where: str,
                      story_id: Optional[str] = None, reopen: bool = True) -> dict:
    """Record a minor signal for `user` on their review. ``reopen`` (the account
    wasn't already held) starts a new open review; otherwise the signal is added
    to the current one, decision unchanged."""
    uid = user.get("id") or ""
    now = time.time()
    doc = storage.shared_get(_AGE_REVIEWS, uid) or {"id": uid, "user_id": uid, "signals": [], "log": []}
    doc["username"] = user.get("username")
    sig = {"at": now, "where": where, "excerpt": signal_excerpt(text, match),
           "match": (match or "")[:120], "story_id": story_id}
    doc["signals"] = (doc.get("signals") or [])[-(_AGE_SIGNALS_KEPT - 1):] + [sig]
    doc["last"] = now
    if reopen or not doc.get("status"):
        doc.update(status="open", opened=now, decided_at=None, decided_by=None)
        doc["log"] = (doc.get("log") or [])[-49:] + [{"at": now, "by": "LANTERN",
                                                       "what": f"Held: {where} signal"}]
    storage.shared_save(_AGE_REVIEWS, uid, doc)
    log_event("minor_signal", where, sig["excerpt"], user)
    return doc


def get_age_review(uid: str) -> Optional[dict]:
    return storage.shared_get(_AGE_REVIEWS, uid)


def decide_age_review(uid: str, status: str, by: str, note: str = "") -> Optional[dict]:
    """Record the admin's decision (kept / cleared / suspended / reopened)."""
    doc = storage.shared_get(_AGE_REVIEWS, uid)
    if not doc or status not in AGE_REVIEW_STATUSES:
        return None
    now = time.time()
    doc.update(status=status, decided_at=now, decided_by=by)
    words = {"open": "Reopened", "kept": "Kept restricted", "cleared": "Cleared (adult)",
             "suspended": "Suspended the account"}[status]
    doc["log"] = (doc.get("log") or [])[-49:] + [{"at": now, "by": by,
                                                   "what": words + (f" — {note.strip()[:300]}" if note.strip() else "")}]
    storage.shared_save(_AGE_REVIEWS, uid, doc)
    return doc


def list_age_reviews() -> list[dict]:
    """Open reviews first (oldest first: they've waited longest), then the rest, newest first."""
    docs = storage.shared_list(_AGE_REVIEWS)
    open_ = sorted((d for d in docs if d.get("status") == "open"), key=lambda d: d.get("opened") or 0)
    rest = sorted((d for d in docs if d.get("status") != "open"),
                  key=lambda d: d.get("last") or 0, reverse=True)
    return open_ + rest


# ---------------------------------------------------------------------------
# The safety log (global): blocked requests + anonymous crisis-card counts
# ---------------------------------------------------------------------------

_EVENTS = "safety_events"
_EVENT_CAP = 500


def log_event(kind: str, reason: str = "", text: str = "",
              user: Optional[dict] = None) -> dict:
    """Record a refused request for the admin to review (kept to the newest 500)."""
    eid = storage.new_id()
    doc = {
        "id": eid, "kind": kind, "reason": reason, "text": (text or "")[:500],
        "user_id": (user or {}).get("id"), "username": (user or {}).get("username"),
        "created": time.time(),
    }
    storage.shared_save(_EVENTS, eid, doc)
    events = storage.shared_list(_EVENTS)
    if len(events) > _EVENT_CAP:
        for old in sorted(events, key=lambda e: e.get("created") or 0)[:len(events) - _EVENT_CAP]:
            storage.shared_delete(_EVENTS, old.get("id", ""))
    return doc


def list_events(limit: int = 100) -> list[dict]:
    events = sorted(storage.shared_list(_EVENTS),
                    key=lambda e: e.get("created") or 0, reverse=True)
    return events[:max(0, limit)]


def count_crisis_card() -> None:
    """Count one crisis-resource card shown. Only a monthly number is kept —
    never the message, the story or who it was (California's reports from
    July 2027 ask for exactly this kind of count)."""
    key = "crisis-" + time.strftime("%Y-%m", time.gmtime())
    doc = storage.shared_get("safety_stats", key) or {"id": key, "month": key[len("crisis-"):], "count": 0}
    doc["count"] = int(doc.get("count") or 0) + 1
    storage.shared_save("safety_stats", key, doc)


def crisis_stats() -> dict:
    months = sorted((d for d in storage.shared_list("safety_stats")
                     if str(d.get("id", "")).startswith("crisis-")),
                    key=lambda d: d.get("month", ""), reverse=True)
    return {"total": sum(int(d.get("count") or 0) for d in months),
            "months": [{"month": d.get("month"), "count": int(d.get("count") or 0)} for d in months]}


# ---------------------------------------------------------------------------
# TAKE IT DOWN Act requests (global)
# ---------------------------------------------------------------------------

_TAKEDOWNS = "takedowns"
TAKEDOWN_HOURS = 48
TAKEDOWN_STATUSES = ("open", "removed", "resolved", "rejected")


def create_takedown(*, name: str, contact: str, location: str, relationship: str,
                    details: str = "") -> dict:
    now = time.time()
    tid = storage.new_id()
    doc = {
        "id": tid,
        "name": (name or "").strip()[:200],
        "contact": (contact or "").strip()[:300],
        "location": (location or "").strip()[:2000],
        "relationship": relationship if relationship in ("self", "authorized") else "self",
        "details": (details or "").strip()[:4000],
        "good_faith": True,
        "status": "open",
        "created": now,
        "deadline": now + TAKEDOWN_HOURS * 3600,
        "log": [],
    }
    storage.shared_save(_TAKEDOWNS, tid, doc)
    return doc


def get_takedown(tid: str) -> Optional[dict]:
    return storage.shared_get(_TAKEDOWNS, tid)


def save_takedown(doc: dict) -> None:
    storage.shared_save(_TAKEDOWNS, doc["id"], doc)


def list_takedowns() -> list[dict]:
    """Open requests first (soonest deadline first), then the rest, newest first."""
    docs = storage.shared_list(_TAKEDOWNS)
    open_ = sorted((d for d in docs if d.get("status") == "open"),
                   key=lambda d: d.get("deadline") or 0)
    done = sorted((d for d in docs if d.get("status") != "open"),
                  key=lambda d: d.get("created") or 0, reverse=True)
    return open_ + done


def add_takedown_log(doc: dict, by: str, what: str) -> None:
    doc.setdefault("log", []).append({"at": time.time(), "by": by, "what": what[:500]})


# ---------------------------------------------------------------------------
# Removing an image and its byte-identical copies (TAKE IT DOWN Act, §3)
# ---------------------------------------------------------------------------

_MEDIA_RX = re.compile(r"/(images|avatars|pfp)/([A-Za-z0-9_-]{1,64})\.(png|jpe?g|webp|gif)(?![A-Za-z0-9])",
                       re.IGNORECASE)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _scopes() -> list[Optional[str]]:
    """Every place per-user media can live: the unscoped store + each account."""
    from . import auth   # local import: auth imports storage too
    out: list[Optional[str]] = [None]
    for u in auth.list_users():
        uid = u.get("id")
        if storage.is_safe_id(uid):
            out.append(uid)
    return out


def _drop_media_file(scope: Optional[str], base: Path, path: Path) -> str:
    """Delete one media file and clear whatever points at it. Returns a label."""
    name = path.name
    stem = path.stem
    with storage.using_scope(scope):
        if base == storage.IMAGES_DIR:
            storage.delete_gallery_item(stem)
            label = f"gallery image {name}"
        else:
            url = f"/avatars/{name}"
            for c in storage.list_characters():
                if c.get("avatar_image") == url:
                    c["avatar_image"] = None
                    storage.save_character(c)
            label = f"avatar {name}"
    try:
        path.unlink()
    except OSError:
        pass
    return label + (f" (account {scope})" if scope else "")


def remove_media(location: str) -> dict:
    """Remove the LANTERN image a takedown points at, plus every byte-identical
    copy across galleries, character avatars and profile photos. Returns
    {"ok", "removed": [labels], "detail"}."""
    m = _MEDIA_RX.search(location or "")
    if not m:
        return {"ok": False, "removed": [],
                "detail": "That isn't a LANTERN image link — remove it by hand, then mark it resolved."}
    kind, stem, ext = m.group(1).lower(), m.group(2), m.group(3).lower()
    name = f"{stem}.{ext}"
    found: list[Path] = []
    if kind == "pfp":
        p = storage.profile_photo_dir() / name
        if p.is_file():
            found.append(p)
    else:
        base = storage.IMAGES_DIR if kind == "images" else storage.AVATAR_DIR
        for scope in _scopes():
            with storage.using_scope(scope):
                p = storage.scoped_dir(base) / name
            if p.is_file():
                found.append(p)
    if not found:
        return {"ok": False, "removed": [],
                "detail": "No file at that link any more — it may already be gone."}
    digests = {_sha256(p) for p in found}
    removed: list[str] = []
    for scope in _scopes():
        for base in (storage.IMAGES_DIR, storage.AVATAR_DIR):
            with storage.using_scope(scope):
                d = storage.scoped_dir(base)
            if not d.is_dir():
                continue
            for p in list(d.iterdir()):
                if p.is_file() and _sha256(p) in digests:
                    removed.append(_drop_media_file(scope, base, p))
    pdir = storage.profile_photo_dir()
    if pdir.is_dir():
        from . import auth
        for p in list(pdir.iterdir()):
            if p.is_file() and _sha256(p) in digests:
                try:
                    p.unlink()
                except OSError:
                    pass
                if storage.is_safe_id(p.stem):
                    auth.set_avatar(p.stem, None)
                removed.append(f"profile photo {p.name}")
    return {"ok": bool(removed), "removed": removed,
            "detail": (f"Removed {len(removed)} file(s), including identical copies."
                       if removed else "Nothing was removed.")}
