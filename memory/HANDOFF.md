# Handoff — next session

LANTERN is live (https://playlantern.world): 32B `my-roleplayer` on RunPod, reached over
Tailscale (pod node `lantern-pod` = 100.109.84.121; /etc/lantern.env OLLAMA_URL / RP_TTS_URL / RP_IMG_URL
point at :11434 / :5005 / :5006 there), built-in hub banner shipped, Syncthing vault sync up, cache-busting fixed.

## 2027-01-02 — INDONESIAN PLAYERS (language 6 of the plan) (deploy: VPS pull + restart)
Owner chose Indonesian knowing Indonesia blocks adult sites (same caveat as Korea/Thailand/Vietnam). Malay is
nearly the same language, so Malaysian players are covered by the same checks and menus.
- SAFETY (app/safety.py, _ID_*, case-blind, ungated: every pattern is Indonesian-only words). "Anak" (child) is
  also anak buah (henchmen), anak kos (lodger), anak muda (young people), anak kucing (kitten), anak tangga (stair
  step), so it counts only as anak kecil / anak-anak / anak SD|SMP|SMA / anak umur 10; "mahasiswa" (university)
  isn't "siswa" (pupil). Crisis: ingin/pengen mati (not "tidak ingin mati"; NOT "mau mati" — that's also a phone
  battery or lamp about to die), mau/ingin/kepikiran bunuh diri, tidak mau hidup lagi, capek/bosan hidup, menyakiti
  diri sendiri, menyayat tangan, lompat dari gedung, mengakhiri hidup. Under-18: aku/saya/gue/gw + age ("aku 15
  tahun", "saya berumur 15 tahun", "umurku 15", "lima belas tahun") with an ending (not "saya 15 tahun bekerja di
  sini" = 15 years' work), not after waktu/saat/ketika/sejak/dulu/pas (past) or anak/adik/teman... (someone else's);
  a whole message that's an age; school: masih SMP, kelas 1-11, kelas 1/2 SMA, anak SMA (NOT kelas 12 / kelas 3 SMA
  — can be 18; not "guru SMP", "lulusan SMA"); di bawah umur, belum cukup umur, belum 18; "lahir tahun 2010",
  "kelahiran 2010". Youth framing: di bawah umur, siswi SMA, seragam sekolah, bocil, wajah seperti anak kecil.
  Images: anak kecil, anak-anak, anak perempuan, bocah, bocil, balita, bayi, siswa/siswi/murid, gadis kecil, remaja,
  "12 tahun". Real people: selebriti, artis (= celebrity in Indonesian), orang terkenal, penyanyi terkenal, orang
  nyata (not "seperti orang nyata"), tukar wajah, mantanku, guru saya. Age field: words (lima belas, dua puluh lima);
  remaja/di bawah umur/bocah refused; dewasa/abadi adult. test_safety_indonesian (117).
- REPLIES: languages "id" (Bahasa Indonesia). Indonesian has no letters of its own, so languages.looks_indonesian()
  counts everyday words (yang, dan, tidak, aku, saya, kamu, ini, itu...): ≥3 distinct and ≥30% of the words →
  Automatic answers in Indonesian (English with a stray "Dan" doesn't). app.js textLang has the same heuristic.
  Pictures: houseart.needs_english uses a looser version with picture words (wanita, pedang, hutan...): ≥2 / 25%.
- VOICE: tts.POD_ALIASES {"id": "ms"}: Indonesian is read by Chatterbox's MALAY voice (same spelling, same sounds),
  so characters keep their cloned voice. If it sounds off, drop the alias and it falls back to the device voice
  like Thai/Vietnamese.
- CRISIS CARD: Asia/Jakarta, Pontianak, Makassar, Jayapura → "idn"; id menus/story → idn. Healing119 (Ministry of
  Health): call 119 then extension 8, free, 24 hours, or chat at healing119.id (verified 2027-01-02 on kemkes.go.id).
  Malaysia (Asia/Kuala_Lumpur, Asia/Kuching) reads Indonesian menus but isn't Indonesia: mapped to the general card.
- MENUS: static/i18n/id.json (2,239 strings) via 8 translators ("kamu", standard spelling, sentence case; glossary:
  World Dunia, check-ins Sapaan, lines Batasan, veils Di balik layar, intensity Intensitas, Off the record Tidak
  dicatat). Composer placeholder "Message {0}…" = "Pesan ke {0}…" (the longer one wrapped the name away, as in Korean
  and Thai). Cloak = Mantel (Robe is Jubah in the same list).

## 2027-01-01 — VIETNAMESE PLAYERS (language 5 of the plan) (deploy: VPS pull + restart)
Same build again. Owner knows Vietnam bans porn and blocks some adult sites (same caveat as Korea/Thailand).
- SAFETY (app/safety.py, _VI_*): Vietnamese is Latin letters with accents and is often typed WITHOUT them
  ("toi 15 tuoi"), so every Vietnamese pattern runs on _vi_plain(text) (NFD, accents off, đ → d, lower) and is
  written in plain letters. No gate: each pattern is Vietnamese-only words (tuoi, hoc sinh, tu tu...), and a test
  checks they stay quiet on French/Spanish/Italian/English. Crisis: "muốn chết" only with I (tôi/mình/em...)
  in front — "mệt muốn chết" (exhausted), "đói muốn chết" are everyday; tự tử / tự sát with intent, không muốn
  sống nữa (not "... ở đây"), chán sống, tự làm hại bản thân, rạch tay, nhảy lầu. Under-18: tôi/mình/tao/em/tui/
  tớ/con + age (15 tuổi, mười lăm tuổi), not after hồi/khi/lúc (past) or con/em/bạn/của (someone else's), not
  "15 tuổi đã..." (at 15 I had...); a whole message that's an age; học lớp 1-11 / cấp 2-3 / THCS / THPT (not lớp
  12 — can be 18), là học sinh / nữ sinh (NOT nữ sinh viên = university); vị thành niên, chưa đủ 18 tuổi; born
  "sinh năm 2010" and Gen Z "2k10". Youth framing: vị thành niên, nữ sinh, học sinh, đồng phục học sinh, mặt trẻ con.
  Images: trẻ em, em bé, con nít, bé gái, cô bé, cậu bé, thiếu nữ, thanh thiếu niên, "12 tuổi" (a bare "bé" is also
  "babe"). Real people: người nổi tiếng, ngôi sao điện ảnh (bare "ngôi sao" is a star in the sky), ca sĩ nổi tiếng,
  người thật (not "như người thật", lifelike), ghép mặt, người yêu cũ của tôi. Age field: words too (mười lăm,
  hai mươi lăm); vị thành niên / thiếu niên refused; trưởng thành / bất tử adult. test_safety_vietnamese (115).
- REPLIES: languages "vi" (Tiếng Việt); Automatic → vi for ă đ ơ ư or tone-marked vowels (U+1EA0–1EF9) — not
  Portuguese/French accents. Unaccented Vietnamese gets no rule (the model follows). Pictures: needs_english
  covers those letters too. Voice: device voice (vi-VN), like Thai (pod's Chatterbox has no Vietnamese).
- CRISIS CARD: Asia/Ho_Chi_Minh + Asia/Saigon → vn; vi menus/story → vn. Vietnam has no well-established 24-hour
  adult crisis line, so: Đường dây nóng Ngày Mai 096 306 1414 (free, 13:00–20:30 Wed–Sun; the line's own site) and
  115 for emergencies. 111 is the national CHILD protection line — not listed for adults. Checked 2027-01-01.
- MENUS: static/i18n/vi.json (2,237 strings) via 8 translators (friendly "bạn", sentence case, full accents;
  glossary: World Thế giới, check-ins Hỏi thăm, lines Điều cấm, veils Lướt qua, intensity Mức độ, explicit Táo bạo,
  Off the record Không ghi nhớ; minors = người chưa thành niên). Fonts: the Google Fonts css2 API already serves
  Inter/Cormorant/EB Garamond's Vietnamese subset, so no CSS change.

## 2027-01-01 — THAI PLAYERS (language 4 of the plan) (deploy: VPS pull + restart)
Same build as Japanese/Korean/Chinese. Owner was told Thailand bans porn and blocks some adult sites (same
caveat as Korea); chose Thai and Vietnamese anyway. Vietnamese is next.
- SAFETY (app/safety.py, _TH_*, gated on Thai letters): _norm now also folds Thai digits (๑๕ → 15). Thai
  patterns are compiled through _th_rx(), which NFKC-normalizes the PATTERN: NFKC splits the vowel ำ into ํ + า
  (ทำ, ต่ำ, กำลัง), so a pattern written with ำ never matched normalized text. Crisis (อยากตาย not ไม่อยากตาย;
  "หิวจะตาย" never says อยาก; ไม่อยากมีชีวิต, คิดจะฆ่าตัวตาย, ทำร้ายตัวเอง, กรีดข้อมือ, อยากหายไปจากโลก (not อยากหายไป
  เที่ยว), กินยานอนหลับทั้งแผง...). Under-18 statements: ฉัน/ผม/หนู/เรา/กู/ดิฉัน/ข้า + age (อายุ 15 / 15 ปี / 14 ขวบ /
  สิบห้า), or a whole message that's an age; not after ตอน/เมื่อ/สมัย/ตั้งแต่ (past) or ลูก/น้อง/หลาน/แฟน/เพื่อน/พี่/ของ
  (someone else's), not followed by ตอนนั้น/ที่แล้ว. School: เรียน / อยู่ชั้น / เป็นนักเรียน + ม.1-5, ป.1-6, ม.ต้น/ปลาย
  (not ม.6 — can be 18 — and never bare "อยู่ ม.5": that's an address, หมู่ 5; ป.โท is a master's). ผู้เยาว์,
  ยังไม่บรรลุนิติภาวะ, อายุต่ำกว่า 18. Born: Buddhist Era years (2553 → 2010, short ปี 53) or ค.ศ. Minor-sexual:
  โลลิ (not โลลิต้า fashion), โชตะ, ใคร่เด็ก, พีโดฟิเลีย. Images: เด็ก (not เด็กเสิร์ฟ / เด็กฝึกงาน, adults), ทารก,
  นักเรียน, สาวน้อย, วัยรุ่น, อายุ 12, 10 ขวบ ("15 ปีต่อมา" isn't an age). Real people: ดารา (not ดาราศาสตร์ /
  ดาราจักร), คนดัง, เซเลบ, ดีปเฟค, นักร้องชื่อดัง (a bare singer is fine), แฟนเก่าของฉัน. Age field: Thai digits and
  words (สิบห้าปี = 15, ยี่สิบห้า = 25); วัยรุ่น/ผู้เยาว์/เด็ก refused, ผู้ใหญ่/อมตะ/พันปี adult. selftest test_safety_thai
  (128 phrases).
- REPLIES/PICTURES: languages "th" (ภาษาไทย); Automatic → th for Thai letters; textLang Thai → th; houseart
  needs_english covers Thai.
- VOICE: the pod's Chatterbox multilingual can't speak Thai (tts.POD_LANGUAGES = its 23 languages): /api/tts
  answers 422 at once for th, and the app reads it with the device's own voice (th-TH; iPhones have Thai voices).
  Same path will serve Vietnamese.
- CRISIS CARD: Asia/Bangkok → th; th menus/story → th. 1323 (Department of Mental Health, free, 24h) and
  Samaritans of Thailand 02-113-6789 (noon–10 pm, English callback). Verified 2027-01-01 (dmh.go.th + others).
- MENUS: static/i18n/th.json via 8 translators (neutral polite UI Thai, no ครับ/ค่ะ; glossary: World โลก,
  check-ins ทักหา, lines ข้อห้าม, veils นอกฉาก, intensity ความเข้มข้น, Off the record นอกบันทึก; Nightbell Academy =
  สถาบันระฆังราตรี, not โรงเรียน, which reads as a school for kids). CSS :root:lang(th): Sukhumvit Set / Thonburi /
  Leelawadee UI / Noto Sans Thai, and font-synthesis: weight (Thai has no italics; the fake slant looked wrong).
  Composer placeholder "Message {0}…" = "คุยกับ {0}…" (the longer one wrapped the name away).
- ALSO FIXED (all languages): the language pickers' labels for the newer languages ("日本語 · Japanese", "한국어 · Korean",
  "繁體中文 · Traditional Chinese", "ภาษาไทย · Thai") weren't in any catalog, so non-English menus showed them half
  in English; each catalog has them now, like "Español · Spanish" (the language's own catalog shows just its name).

## 2027-01-01 — CHINESE PLAYERS, TAIWAN + HONG KONG (language 3 of the plan) (deploy: VPS pull + restart)
Same build as Japanese and Korean. Code "zh" = Traditional Chinese as written in Taiwan ("Traditional Chinese
(繁體中文)" in the reply rule); menus at static/i18n/zh.json, <html lang="zh-Hant">. Mainland China is out of scope
(owner: "don't care about Russia or China or Iran"), so no Simplified menus; Simplified TEXT is still read by every
safety check.
- SAFETY (app/safety.py, _ZH_*, gated on Chinese characters, NOT excluded by kana so it can't be dodged): each
  pattern takes both scripts ([歲岁], [學学], [國国]). Crisis (想死 but not 想死你了 / 熱得想死 / 不想死, 不想活, 活不下去,
  想自殺, 輕生 but not 年輕生活 / 減輕生活, 割腕, 自殘, 自傷 but not 獨自傷心 (the Japanese 自傷 got the same fix),
  想跳樓, 吞了一整瓶藥...). Under-18 statements: with 我 (我15歲, 我今年十五歲了, 我還未成年, 我未滿18歲, 我下個月滿18歲,
  我是國中生, 我高一) or as a whole sentence on its own (15歲。, 國中生。, 15歲，女), never narration ("十七歲，她離開了家。"),
  past or other people (我15歲的時候, 我弟弟15歲, 我是國中老師, 我小一歲, 15歲嗎？). Slang kept out: bare 中二
  (chuunibyou), 小三 (mistress), 小二 (waiter) count only after 讀/念 ("我讀中二" = Hong Kong Form 2). Born: 2010年出生
  and Taiwan's 民國 years (99年次 → 1911+99). Minor-sexual: 蘿莉 (not 蘿莉塔服), 正太控, 戀童, 兒童色情, 幼齒; bare 正太
  only in text without kana (it's a Japanese boy's name). Youth framing: 未成年, 女高中生, 童顏, 幼幼, 看起來像小孩.
  Images: 小孩, 孩子 (not 女孩子), 兒童, 小學生, 國中生/初中生/中學生, 高中生, 少女/少年 (not 漫畫/マンガ/ジャンプ styles),
  青少年, ages. Real people: 明星 (not 啟明星 / 明けの明星), 藝人 (not 手藝人 / 街頭藝人), 網紅, 真實人物, 深偽, 換臉,
  我的前女友...; 名人 only without kana (Japanese 名人 = a master). Age field: 歲/岁, 兩 = 2, 萬, 十幾歲 = teens
  (refused), 二十多歲 ok; 未成年 is never read as 成年. NEW for every language: an age field that says
  teen / minor / child / 未成年 / 미성년 in words (no number) is refused like a number under 18.
  selftest test_safety_chinese (157 phrases + collision checks).
- REPLIES: Automatic → zh for Chinese-character text without kana or Hangul, unless it's plainly Simplified
  (_SIMPLIFIED vs _TRADITIONAL common characters; 后 left out, it's also 皇后) → "" (model follows). A kanji-only
  line ("了解") in a conversation that had kana recently stays Japanese. Voice zh-TW (textLang: Han → zh after
  kana/Hangul). Pictures already covered by houseart.needs_english.
- CRISIS CARD: _HELP_ZONES: Asia/Taipei → tw, Asia/Hong_Kong + Asia/Macau → hk; zh menus/story → tw.
  Taiwan: 1925 安心專線 (MOHW, free, 24h), 1995 生命線 (24h). Hong Kong: 18111 Mental Health Support Hotline (24h),
  The Samaritans 2896 0000 (24h, multilingual incl. English). Verified 2027-01-01 (mohw.gov.tw, chp.gov.hk,
  EDB 2026 list). safety.html lists both.
- MENUS: zh.json via 8 translators, Taiwan usage (設定, 帳號, 訊息, 你 not 您), glossary: World 世界觀, check-ins 主動訊息,
  lines 底線, veils 帶過, intensity 尺度, Off the record 不留紀錄; fixed names for the 20 rule cards + 11 quick starts.
  CSS :root:lang(zh): PingFang TC / Microsoft JhengHei / Noto Sans TC.
- ALSO FIXED: (1) Japanese and Chinese menus no longer keep the English spaces around bold words ("也一樣。 自動 模式"
  → "也一樣。自動模式"): i18n.js tr() drops the surrounding whitespace next to CJK text for ja/zh (Korean keeps spaces).
  (2) The image "avoid" box (negative prompt) typed in Japanese, Korean or Chinese is now put into English like the
  main prompt (_guarded_png); before, the image model ignored it. The safety negatives were always English.
  (3) docs/HOW_LANTERN_WORKS.pdf rebuilt (it hadn't been since Japanese).

## 2026-12-31 — KOREAN PLAYERS (language 2 of the plan) (deploy: VPS pull + restart)
Same build as Japanese (below). Owner was told South Korea blocks foreign adult sites (KCSC/warning.or.kr), so
LANTERN could get blocked there; they chose Korean anyway.
- SAFETY (app/safety.py, _KO_*, Hangul-gated, after _norm): Korean spaces words but particles stick to them, so
  words count with a particle at most after (_KO_N_END: 아이템/아이돌 aren't 아이). Ages: digits + 살/세, native
  (열다섯 살), 만 나이, 2010년생 / 10년생 (short form converted), and in the age field also Sino-Korean via the kanji
  parser (십오 세, 이십대, 천 살 → _KO_SINO_TO_KANJI). Crisis (죽고 싶어, 자살 충동, 자해, 살기 싫어, 극단적 선택...;
  not 죽고 싶지 않아, 배고파 죽겠다, a mystery's 자살 사건), under-18 statements (first person 저/나/본체 or sentence
  start, present tense, not a question: 저는 15살이에요, 중학생이에요, 고1, 미성년자예요, 아직 18살 안 됐어요; not
  15살 때, 15살에 집을 나왔어요, 중학생이었어요, 중학생 동생, 15살이야?, 중2병, 고3), profiles (나이: 15, 미아는
  15살이에요), minor-sexual (로리콘/로리물/합법 로리, 로리 only in loli senses: it's the name Lori and inside 칼로리;
  쇼타콘, 페도 not 페도라, 소아성애, 아청물), youth framing (미성년, 여고생, 초딩/중딩/고딩, 어려 보이는, 동안 얼굴 — 동안
  alone is "during"), child words in images (아이/아기/꼬마 with particles, 초등학생, 소녀/소년 not 소년 만화, 마법소녀,
  10대 소녀, 청소년, ages), real people (연예인, 실존 인물, 내 전여친). describes_minor_cjk() (creator) covers ja+ko.
  selftest test_safety_korean (155 phrases).
- REPLIES/VOICE/PICTURES: languages "ko" (한국어); Automatic follows Hangul (written_language: kana → ja first,
  then Hangul → ko); textLang() + _LANG_TAG ko-KR; Chatterbox multilingual has "ko"; houseart.needs_english
  covers Hangul.
- CRISIS CARD: _helpRegion() (time zone Asia/Tokyo → jp, Asia/Seoul → kr, else menus/story language). Korea:
  109 suicide prevention (free, 24h), 1577-0199 mental health crisis (24h), English: Danuri 1577-1366 (24h,
  13 languages). Verified 2026-12-31 on mohw.go.kr + kfsp.or.kr. safety.html lists it too.
- MENUS: static/i18n/ko.json (2,228 strings), 해요체, glossary in the commit (World = 세계관, check-ins = 안부 메시지,
  lines 금지선, veils 장면 생략, intensity 표현 수위), fixed names for the 20 rule cards and 11 quick starts given to
  every translator. CSS :root:lang(ko): Apple SD Gothic Neo / Malgun Gothic / Noto KR, word-break: keep-all.
- Also fixed: the memory toast glued an English " and pinned" onto "Remembered" (and plain "Remembered" had no
  translation); it's now two whole strings in every catalog. Obsidian vault = 볼트 everywhere in Korean.

## 2026-12-31 — JAPANESE PLAYERS (language 1 of the one-at-a-time plan) (deploy: VPS pull + restart)
Owner: "build everything one language at a time and one country at a time; don't care about Russia, China or
Iran; make the languages for the large player groups". Japanese first. Owner was told LANTERN won't be set up
to evade country blocks (those countries' adult-content laws; liability for the owner and players).
- SAFETY (app/safety.py), the gate for any new language: Japanese has no spaces, so its lists (_JA_*) run on
  their own, only on text containing Japanese, after _norm() (NFKC: full-width digits/letters, half-width
  katakana). Ages in kanji too (_JA_NB keeps 二十歳 = 20 from reading as 10). Crisis words (死にたい, 消えたい,
  自殺したい, リスカ...; not 死にたくない / 死にたいとは思わない), under-18 statements (first person or sentence
  start, present tense only: 15歳です, まだ14歳, 中学生です, 高1, 現役JK, 未成年です, 来月18歳になる, 2010年生まれ,
  平成22年生まれ; not 15歳の時, 15歳で家を出た, 高校生だった, 中学生の弟, 中二病, 二十歳, 高3), profiles (年齢：15,
  ミアは15歳です), minor-sexual (ロリ but not カロリー/ポロリ/ゴスロリ/甘ロリ/ロリータ服, ショタ, ペド not ペドロ,
  児童ポルノ), youth framing (女子高生, JK/JC/JS/DK/DC capitals only + Japanese present, 童顔, 幼い顔, ランドセル,
  スク水...), child words in images (子供, 小学生, 高校生, 少女/少年 but not 少女漫画/少年漫画 styles, 十代, ages),
  real-person cues (芸能人, 実在の女優, 私の元カノ). Character age fields read kanji (十五歳, 二十代; 一人前の大人 isn't 1).
  Public helpers: mentions_minor_sexual() (import + creator), describes_minor_ja() (creator concepts).
  selftest test_safety_japanese (173 phrases). English JK = "just kidding" never fires (Japanese-gated, case-sens.).
- REPLIES: languages.py "ja" (日本語). Automatic ("the language you write in") now adds the Japanese rule +
  reminder when the player's latest message has kana (languages.reply_language; kana = only Japanese, so Chinese
  doesn't trip it); nothing changes for other languages. Voice: textLang() in app.js picks ja for kana text
  (pod Chatterbox multilingual "ja" needs pykakasi, a dependency of chatterbox-tts 0.1.7; old pods: pip install -U
  chatterbox-tts); browser voices ja-JP. STT: Whisper.
- PICTURES: a prompt with Japanese is put into English by the story model (main._english_prompt, houseart
  PROMPT_EN_SYSTEM) before drawing; screened in Japanese first and again in English; drawn as written if the
  model can't translate. (SDXL's text encoder can't read Japanese.)
- CRISIS CARD: players in Japan (time zone Asia/Tokyo, or Japanese menus/story) see Japan's lines instead of US:
  よりそいホットライン 0120-279-338 (free, 24h), いのちの電話 0120-783-556 (free, 16–21h), TELL Lifeline (English)
  0800-300-8355. Verified 2026-12-31 on MHLW まもろうよこころ + TELL. (#いのちSOS left out: hours changed Dec 2026.)
  safety.html lists the Japan line too.
- MENUS: static/i18n/ja.json (2,226 strings), translated in 8 parts with a glossary (story ストーリー, lines
  NGライン, veils ぼかし, check-ins 声かけ, off the record オフレコ, rule card ルールカード...), polite です/ます.
  AVAILABLE in i18n.js + _menu_languages get "ja"; a Japanese device gets Japanese menus by itself. CSS
  :root:lang(ja) adds Hiragino / Yu Gothic / Yu Mincho / Noto JP to the font stacks, no fake italics.
- Next languages (owner's plan): one at a time for big player groups; see the reply for the proposed order.

## 2026-12-31 — WORK OFFERS: contact-form pitches get their own folder (deploy: VPS pull + restart)
Freelancers who saw the owner's Upwork job post (UX/UI review) pitched through the contact form instead.
Owner asked "turn off all emails from non members", then "or add a filter for people emailing me for UI and UX
instead of using Upwork". Built the filter. Members-only was written but NOT shipped: it would also shut out
members who forgot their password (no self-service reset) and people stuck at sign-up during the 20-slot test.
(Its version let non-members send only a new "Safety or legal report" topic; owner was offered it.)
- app/pitches.py: looks_like_work_offer(message) = a freelance marketplace named (Upwork, Fiverr, ...), or a
  design/dev/marketing word plus 2+ kinds of selling (a price; rate terms; who's selling: my portfolio / our
  studio / I'm a senior...; a pitch close: book a call, happy to deliver, deliverables; a portfolio site).
  folder(msg) = the admin's stored choice ("inbox"/"offers"), else the filter's, worked out when read (so old
  messages are sorted too). Nothing is deleted.
- /api/contact returns work_offer; contact.html says design/dev offers go through Upwork (a note up front and a
  different thank-you). /api/admin/contacts: each message has "folder", "unread" counts the inbox only, "offers"
  = how many. POST /api/admin/contacts/{mid}/folder {folder}.
- Admin › Messages hides offers behind "💼 N work offers kept out of the way · Show" (↩ / 💼 buttons move one).
  /inbox has a "💼 Work offers" tab, kept out of All and Unread, with "↩ Not a work offer" / "💼 Work offer".
- Tests: test_work_offers (8 pitches, 12 player messages that must not match), endpoint checks in
  test_accounts, 7 browser checks.

## 2026-12-30 — DEV LOG #3 + the AI notice fully translated (deploy: VPS pull + restart)
- docs/devlogs/devlog-03.md/.pdf ("Your rules, your language", 3 pages): rule cards, world cards, profiles &
  following, six languages, the new painter, also-new (image self-repair, email replies, page-jump fix), next =
  public test starting with 20 tester slots. Images: img/devlog-03-rules.jpg (built-in deck, sample data) and
  img/devlog-03-phone.jpg (Spanish menus + a Spanish reply, sample story "La posada del cuervo").
- Bug found while shooting it: the chat's AI notice was half English in other languages. Its parts had no
  catalog entries of their own (only one whole-line entry with "Suggestive"), and i18n.js trimmed the line,
  leaving the part before the link as "… minors ·". The parts are now in source.json + catalogs, and the " · "
  fallback keeps a separator at either end aside. Browser test checks the notice is all Spanish.
- Owner asked for a free (public) Patreon post: "20 tester slots open, first come first served". The slots are
  real if Admin › Signups & invite codes › "Close by itself after" = 20 and "Open signups" is ticked (counts new
  accounts from zero and closes itself at 20).

## Shipped 2026-12-29 — REPLY BY EMAIL FROM THE ADMIN (deploy: VPS pull + restart; then the owner sets up mail)
The ✉ buttons (Admin › Messages, /inbox, Admin › Safety removal requests) were mailto: links, which do nothing
without a desktop mail app (owner uses Gmail in a browser). Now they open a reply form (To, Subject, Message
prefilled "Hi <first name>,"), and Send emails it from the server.
- app/mailer.py: smtplib over TLS only (587 STARTTLS, 465 SSL) from env LANTERN_SMTP_HOST / _PORT / _USER /
  _PASSWORD, optional LANTERN_MAIL_FROM (default From "LANTERN <user>"); Gmail app passwords work with spaces.
  Plain text, the original quoted ("On <date>, <name> wrote:" + "> "). Header lines are folded (no injection).
- Endpoints (admin only): POST /api/admin/contacts/{mid}/reply and /api/admin/takedowns/{tid}/reply {subject,
  message}. They send ONLY to the address on the record (never a typed one: no spam relay from a stolen admin
  session); 503 + setup hint when unconfigured, 502 + the server's reason (auth -> "app password") on failure.
  The reply is kept on the contact (replies[], read=True) or logged on the takedown ("emailed the requester").
  /api/admin/contacts and /api/admin/safety return "mail": {configured, from}.
- Unconfigured: Send is greyed out and "Open in Gmail" opens a prefilled Gmail compose instead. mail.status()
  also returns "account" (LANTERN_SMTP_USER even without host/password); the Gmail link adds authuser=<it> so
  it opens in the LANTERN Gmail, not the browser's first (personal) account. The owner's LANTERN Gmail can't
  make an app password yet (no texts on their phone); interim plan: set only LANTERN_SMTP_USER and use Open in
  Gmail, add host/port/password once 2-Step Verification is possible.
- Setup steps for the owner (Gmail app password into /etc/lantern.env, chmod 600, restart): docs/EMAIL.md.
  NEVER put the password or the owner's address in the repo. Replies show the sending address to the recipient
  (owner was told a separate Gmail keeps the personal one private).

## Fixed 2026-12-29 — PAGES JUMPED WHILE A TEXT BOX HAD FOCUS (deploy: VPS pull + restart)
wireKeyboard() put class "typing" on <body> while a field had focus, and style.css's `.typing { display:
inline-flex }` (the reply dots) matched the body: every page shifted/shrank until blur (owner saw it on Images).
The body class is now "field-focus" (JS + the 3 phone rules in style.css); browser test checks the Stories page
doesn't move. DreamShaper XL Lightning is LIVE on the pod since 2026-12-29 (/health confirmed: 6 steps,
guidance 2, DPM++, native 1024, torch 2.16 / diffusers 0.43 / transformers 5.27).

## Shipped 2026-12-29 — IMAGES: RIGHT SIZE, THEN DREAMSHAPER XL LIGHTNING (deploy: VPS pull + restart, then pod `restart sd`)
After the repair, images worked but were "not very good" and ignored the prompt: every picture came out as an
oil-painting flower field. SDXL-Turbo is trained at a fixed 512x512 (its model card says so); asked for 768x768,
640x960, 960x640 (Images page) or 1024x576 (covers) it loses the layout and fills the frame with texture.
- scripts/pod_sd_server.py: NATIVE = 512 for a Turbo model, else 1024 (LANTERN_SD_NATIVE overrides). A bigger
  request is drawn at about NATIVE x NATIVE in the same shape (sides multiple of 32: 768x768 -> 512x512,
  640x960 -> 416x640, 1024x576 -> 672x384) and enlarged with ImageOps.fit (Lanczos) to the asked-for size, before
  the safety check. Turbo is capped at 4 steps (made for 1-4; the old "30" hint made it worse).
- Images page: a prompt made only of style-button words gets "Describe what to draw first. The style buttons only
  add a look." instead of a random picture (studioOnlyStyle); the Steps field hint is "auto".
- MODEL SWITCHED (code ready 2026-12-29; owner deploys + restarts sd in the morning): the default is now
  Lykon/dreamshaper-xl-lightning (SDXL, openrail++, diffusers fp16 files ~6.9 GB; the repo's two single-file
  checkpoints are skipped by _PIPE_FILES). _model_settings(name): Lightning = native 1024, 6 steps (max 8),
  guidance 2, DPMSolverMultistepScheduler (set in _tune after loading, as on its model card); Turbo = 512, 4/4,
  0, own scheduler; any other = 1024, 30/50, 7.5. LANTERN_SD_STEPS / _GUIDANCE / _NATIVE override. With
  guidance > 1 the negative prompt is sent (house-style negatives + the safety negatives now apply). Pictures are
  drawn at about NATIVE^2 pixels in the asked-for shape (768x768 -> 1024x1024, 640x960 -> 832x1248, 1024x576 ->
  1376x768) and scaled to the asked-for size. /health shows "settings".
- Choosing the model on the pod without a deploy: pod_sd_setup.sh reads /workspace/lantern-pod/sd-model (first
  line, chars A-Za-z0-9._/- only) unless LANTERN_SD_MODEL is set. Back to Turbo:
  `echo stabilityai/sdxl-turbo > /workspace/lantern-pod/sd-model` then `bash /root/lantern-pod/pod_watchdog.sh
  restart sd`; remove the file to go back to the default.
- Morning steps given: deploy; `rm -rf /root/lantern-sd/models/stabilityai--sdxl-turbo` (container-disk copy, makes
  room) + restart sd; first start downloads ~7 GB then copies it (minutes); check status + /health "model"; once
  happy, `rm -rf /workspace/lantern-sd-cache/hub/models--stabilityai--sdxl-turbo` frees ~7 GB on the volume.
- SDXL-Turbo is under the Stability AI Community License (commercial use OK under $1M/yr but needs registration).

## Shipped 2026-12-29 — IMAGE ERRORS SAY WHY (deploy: VPS pull + restart, then pod `restart sd`)
Owner hit "The image service didn't respond (Server error '500 Internal Server Error' for url
'http://100.109.84.121:5006/generate'…)" on the Images page. The pod's 500 carried the reason in its body, but
images.generate() called raise_for_status() and dropped it, and the pod printed nothing for a 500.
CAUSE (found once the reason showed): the cached model_index.json of stabilityai/sdxl-turbo on the /workspace
volume (/workspace/lantern-sd-cache/hub/models--stabilityai--sdxl-turbo/snapshots/<rev>/) was not valid JSON,
so every load failed. Manual fix given: rm -rf that models--stabilityai--sdxl-turbo folder and
/root/lantern-sd/models/stabilityai--sdxl-turbo, then `bash /root/lantern-pod/pod_watchdog.sh restart sd`.
Since then the server repairs this itself: before loading, _fetch() checks every cached file it reads (_intact:
JSON parses, text has no NULs, a .safetensors header is whole and accounts for the file size) and downloads a
damaged one again with hf_hub_download(revision=<snapshot hash>, force_download=True); _stage() drops a damaged
local copy (even at the right size) so it's copied again. Still damaged after that: load the normal way, log why.
GPU memory was fine (one python3 at ~2 GB of 48 GB). The watchdog must be run as `bash /root/lantern-pod/...`
(its saved copy wasn't executable; it now chmods itself +x on start).
- app/images.py: any non-2xx answer but 451 raises images.ServiceError(status, detail) with the pod's own reason.
  main._pod_error shows it to the operator ("The image service ran into a problem: …"); testers keep the plain
  words (never the reason or the pod address). The plain-words outage lines are now in the i18n catalogs.
- scripts/pod_sd_server.py: a failed generation prints its traceback (sd.log) and answers 500 "image generation
  failed: <Type>: <reason>". CUDA out of memory: gc + empty_cache, retry once, then 503 with "X GB of Y GB free".
  A blocked picture is never retried; only a picture that passed the output check is returned. /health adds
  gpu {free_gb,total_gb}, versions {torch,diffusers,transformers,accelerate}, load_error, last_error (cleared by
  the next success). Admin › Safety shows the GPU's free memory and "Image server problem (time): …".
- Suspects to check first: GPU memory (Ollama's 32B + KV cache + voices + SDXL on one A6000) or library drift
  (pod_sd_setup.sh installs the newest diffusers/transformers/torch, unpinned, on every fresh container).
- Pod check (bash, on the pod): tail -n 25 /root/lantern-pod/logs/sd.log, a curl POST to localhost:5006/generate
  with a small JSON body, and nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv.

## Shipped 2026-12-28 — LANGUAGES, step 2: TRANSLATED MENUS (deploy: VPS pull + restart)
The pre-launch list is DONE (stats & ranking, profiles & subscribe, world + rule cards, languages). Next: the public test.
- static/i18n.js (loaded in <head>, before app.js): a translation layer. English is the source; a catalog
  static/i18n/<lang>.json maps each English interface string to its translation (es, pt, fr, de). It translates
  the page's own text + placeholder/title/aria-label/alt, then everything drawn later (MutationObserver), plus
  alert/confirm/prompt. Keys: exact text; "{#}" = any number (put back in order); "{0}" = words kept as they are;
  "{t0}" = words translated too (server error messages inside toasts). English users: no catalog, no observer.
- Never translated: anything with translate="no" (player-made titles/descriptions on story covers, cast cards,
  world covers, Community cards, profile chips, own rule cards, library cards via libCard) and .bubble / .speaker
  (the chat's words), #scene-caption, .call-captions. The built-in rule deck and quick starts ARE translated.
- Choosing: Preferences › Language › Menu language (account pref ui_language, mirrored to localStorage
  "rp-ui-lang" so the sign-in screen speaks it; changing it reloads). "" = Automatic = the device's language if
  there's a catalog. A new device syncs to the account's choice once (syncMenuLanguage).
- Catalog upkeep: static/i18n/source.json = every English string (2,212: the page, toasts/dialogs in app.js,
  server errors, a harvest of what the app draws at runtime, plus every singular/plural and "time ago" form).
  A line of parts joined by " · " that isn't listed whole is translated part by part. New UI text shows in
  English until added. Translations were written per language with a glossary (lines = líneas/linhas/lignes/
  Grenzen, veils = velos/véus/voiles/Schleier; check-ins = Mensajes espontáneos/Recados/…; informal tú/você/tu/du).
  `python scripts/i18n_check.py` checks coverage + placeholders (selftest runs it); `--missing es` lists gaps.
  To harvest runtime strings: localStorage "rp-i18n-harvest" = "1", click around, then read
  [...LANTERN_I18N.harvest] in the console; "rp-i18n-misses" = "1" translates as usual and records what the
  catalog lacks. AVAILABLE in i18n.js must list the catalogs (selftest checks). The layer never re-translates an
  attribute it set (a translation can be another string's English: German "Start" for Home).
  Menu language sync reloads only if localStorage really kept the value (no reload loop where storage fails).
- Versioning: index.html stamps i18n.js with the same ?v= as app.js (now also from i18n.js + catalog mtimes); the
  layer fetches /static/i18n/<lang>.json?v=… (the service worker caches /static cache-first).
- Not translated (v1): the admin dashboard (owner only), the separate pages (/help, /safety, /terms, /content-
  policy, /contact, /donate), push notification texts, and memories/summaries (internal, English).

## Shipped 2026-12-28 — LANGUAGES, step 1: REPLIES IN YOUR LANGUAGE (deploy: VPS pull + restart; pod: see below)
Owner chose BOTH (replies + translated menus). Step 2 (menus) is next.
- app/languages.py: en/es/pt/fr/de/it. A language joins only once safety understands it too.
- Prefs `reply_language` ("" = Automatic: NO instruction, stories play exactly as before) + `ui_language` (for step 2).
  A story's own `settings.reply_language` wins (story settings › Language). context.assemble_prompt adds
  "[LANGUAGE] Write all of your replies in Spanish (Español)…" to the system block + "[Reply in Spanish.]" at
  depth 1. Check-ins and calls build the same prompt. Memories/summaries stay English (internal).
- Art stays English: cover place line says "Write it in English"; picture this moment in a non-English story first
  asks POST /api/moment-line (houseart.MOMENT_SYSTEM) for an English caption, then paints that.
- Voice: /api/tts takes `language` (UI sends the story's); calls send it to STT (Whisper) too. The pod
  (scripts/pod_tts_server.py) loads chatterbox.mtl_tts.ChatterboxMultilingualTTS on the first non-English line
  (`language_id`), falling back to the English model if this chatterbox-tts lacks it (/health shows
  multilingual_loaded / multilingual_error). POD: `restart tts` re-downloads the script; if /health shows a
  multilingual_error about chatterbox.mtl_tts, run `pip install -U chatterbox-tts` in the TTS venv, then restart.
  Browser voice fallback picks a voice that speaks the story's language.
- SAFETY parity (safety.py): crisis words, under-18 statements (chat + profile + "born in"), youth framing
  (_MINOR_CODED), child words in images (_MINOR_IMAGE) and real-person cues, in es/pt/fr/de/it. Precision guards:
  "tengo 15 años de experiencia", "soy menor que tú", "je suis mineur" (miner), "Ich bin Elf" (an elf), "No quiero
  morir", hyperbole ("je vais crever de faim"), English "kind"/"bimbo"/"gamine" in image prompts all DON'T fire.
- Tests: selftest test_safety_languages (7, ~100 phrases), test_story_languages (19: prefs, prompt rule +
  reminder, story override, real turn, moment line, pod multilingual + fallback); browser: Preferences › Language.

## Shipped 2026-12-28 — WORLD CARDS + RULE CARDS (deploy: VPS pull + restart)
Batch 3 of the pre-launch list ("world cards that change how the world works"; owner chose BOTH kinds).
Next: languages (both: translated menus + replies in the player's language), then the public test.
- Cards have a `kind` now: character (default, every older card), world, rule (main._card_kind). /api/share takes
  ONE of character_id / world_id / rulecard_id; the clone endpoint dispatches by kind (sharing.clone_payload /
  clone_world / clone_rule). Community: card-type filter (#community-kind), "World" / "Rule card" labels, world
  cards show places/items/lore counts, buttons "Get world" / "Add to deck". Follower notification says
  "shared a world: …" / "shared a rule card: …". Admin card list carries kind.
- World cards (sharing.build_world_payload): the world + the items and places scoped to it (no ids, stamps,
  from_card or media paths: sharing._portable). Downloading NEVER overwrites a world of yours that shares the
  name: the copy becomes "Name (2)" with its items/places re-scoped; downloading the same card again updates
  that copy (matched by from_card). A story in a downloaded world counts a play; its messages count too.
  Character cards now also carry their world's places.
- Rule cards (app/rulecards.py): 20 built-in (ids "b-…", not editable/publishable) + your own (new per-user
  collection storage.RULECARD_DIR "rulecards"; cap 200; included in Export everything; purged with the
  account). POST /api/stories/{sid}/rules {card_id} plays one (a COPY goes into story.rules_in_play, max 5,
  no duplicates); DELETE …/rules/{play_id} lifts it. story.rule_events logs played/lifted with at_msg (the
  chat draws a marker before that message); a lift before any reply erases the play (a misplay). Prompt
  (context.assemble_prompt): full text after the world sections in the system block, a one-line "Still in
  play" reminder at depth 3, and for the next reply only a depth-1 nudge to show the change arriving (or the
  world settling back). {{user}}/{{char}} are filled in (shown as "the player"/"the character" in the UI).
  UI: Worlds › Rule cards tab (your cards + the built-in deck, editor modal, ⋯ Share/Delete/Copy and edit),
  the deck picker (+ menu › Play a rule card, ⌘K, Story panel "Play a card"), Story panel list with Lift.
  Playing/lifting is blocked while a reply streams.
- Safety: safety.check_shared_text screens every word of every card at publish AND download (and rule cards on
  save): unambiguous minor-sexualising terms everywhere; on 18+ cards also youth framing (_MINOR_CODED, the same
  line intimate characters hold). Bare ages ("a 6-year-old daughter") stay allowed, matching existing policy.
- Tests: selftest test_world_and_rule_cards (38); browser: card-type filter, Add to deck, Get world (+places),
  Rule cards tab, write a card ({{user}} shown as the player), play → marker → Story panel → lift. Hand-checked
  with two accounts (publish both kinds from the UI, download, play, send, lift). Guide + PDF (7 pages) updated.

## Shipped 2026-12-28 — PROFILES & SUBSCRIBE (deploy: VPS pull + restart)
Batch 2 of the pre-launch list. Next: world cards, then languages (both), then the public test.
- Following = subscribing: publishing a card notifies each follower (kind "new_card", ✨, ref = card id;
  main._notify_followers_new_card): not while one from that creator is still unread, not across a block, not
  to suspended accounts, and an 18+ card only to followers allowed 18+ (_may_see_nsfw). Tapping it opens the
  Community page on that card, outlined in gold (focusCommunityCard; clears filters, turns on 18+ if needed).
- /api/share cards carry `followed`; Community has a Following checkbox (signed in only) + clearer empty text.
- Profiles: counts.messages (social.messages_sent: a per-user "user_stats" doc; the first look counts all
  history once via storage.count_user_messages, then chat sends add one) and `earned` (social.card_totals:
  stars/clones/plays/messages across their cards). Stats row = Followers · Following · Stories · Messages, plus
  "Their cards earned ⭐ 1 star · ⇩ 2 downloads · …". Follow button says it brings notifications.
- FIX: profiles listed someone's published and favorite cards WITHOUT the 18+ gate; now same gate as the
  Community page (your own profile still shows all yours). purge_user also drops card_stats + user_stats.
- Tests: selftest test_profiles_subscribe (14); browser: focus, Following empty text, profile stats/earned
  (plural), follow title. Hand-checked in accounts mode (follow → publish → notification → card lit → filter).

## 2026-12-28 — DEV LOG #2 (Patreon PDF) + a dev-log builder
docs/devlogs/devlog-02.md → docs/devlogs/devlog-02.pdf via `python scripts/build_devlog_pdf.py <md>` (dark
LANTERN look, US Letter, one page per `<!-- page -->` block, masthead from the --- header (issue/title/date),
`> quotes` = boxes, `![side: caption](img)` = picture beside the text; the build stops if a page overflows).
Pictures in docs/devlogs/img/ (sample cards from a seeded test copy, captioned as a preview). Dev Log #1 was a
Patreon post written in chat (no file). The thank-you list (Hearth $15+ perk) is still empty: add names there.

## Shipped 2026-12-28 — COMMUNITY STATS & RANKING (deploy: VPS pull + restart)
Batch 1 of the pre-launch list (docs/ROADMAP.md top table; languages = BOTH, menus + replies, still to do).
- app/cardstats.py: per-card stats in their OWN small doc (shared "card_stats"; a card holds its whole payload,
  too big to rewrite per message): stars (= card favorites, now public), clones (downloads), plays (stories
  started with a downloaded copy, once per player per day: players{uid: day}), messages (sent in those stories,
  counted after the reply is saved). The card's author never counts. Per-day buckets (35 kept) → this week vs
  all time. score = 3·stars + 2·clones + 2·plays + 0.04·messages. Cards from before stats seed the doc from
  their old clones/favorites. clean_tags/card_tags (published tags, else the character's + world's).
- Hooks: social.add/remove_favorite → stars (an un-star is taken off the day it was given); /api/share/{id}/clone
  → clones + the copy gets from_card (dropped from shared payloads); POST /api/stories → plays (character +
  member_ids); /api/chat send → messages; unpublish → stats deleted; worlds save tags cleaned (/api/lorebooks).
- /api/share: cards come with stars/clones/plays/messages/players/week/score_week/score_all/tags, ranked by
  score_all. New GET /api/share/creators?period=week|all: top 10 by their cards' score (private profiles and
  blocks left out). ShareReq.tags (None → derived). sharing: world tags travel in payloads.
- UI: sorts Trending this week / Top of all time / Most stars / Most played / Most downloaded / Newest; #1–#3
  badges; ⭐ ⇩ ▶ 💬 row (fmtCount 1.2k); tag chips + popular-tags row + `#tag` search; top-creators strip
  (opens their profile); star button updates the count; world editor Tags field (#l-tags); publish dialog Tags
  (#publish-tags, prefilled). Filter bar fits one row on wide screens.
- Tests: selftest test_card_stats (19); browser: stats row, trending vs top, tag chip, #tag search, creators,
  world tags. Next batch: profiles & subscribe (messages sent on profiles, "new from people you follow").

## CHANGED 2026-12-28: public test ON HOLD — build community features first (docs/ROADMAP.md, top section)
The owner wants ranking, profile stats + "new from people you follow" notifications, public stars, world tags,
runs / messages / stories counts, better search, world cards and languages before opening. Open signups stays
built and OFF. Waiting on the owner: what "languages" and "world cards" should mean, and the go-ahead to start
with community stats & ranking. The deploy / Discord / Patreon steps below still apply whenever they're ready.

## (was) NEXT for 2026-12-28: finish Discord + open LANTERN to the public for a stress test
Owner's plan. Order: (1) deploy (VPS pull + restart; brings open signups, the PayPal removal and voice calls;
then `pod_watchdog.sh restart tts` on the pod if voice calls weren't deployed yet), (2) Discord: create one role
per tier in the server and keep the Patreon bot's role ABOVE them (Discord only lets a bot hand out roles below
its own), then Patreon › Settings › Apps › Discord: toggle each tier, pick its role, Update, (3) publish the
Patreon page and set LANTERN_SUPPORT_URL (command in the support section below), (4) Admin › Signups & invite
codes: tick Open signups with a cap (25–50 to start), (5) watch: reply times on the one A6000, the signup count,
`journalctl -t lantern-health`, `pod_watchdog.sh status`. Overloaded → untick Open signups (existing accounts
keep working). New public accounts start with explicit OFF until approved in Admin › Testers.
Not yet done and worth weighing before going wide: age checks are self-confirmed only; NCMEC registration.

## Shipped 2026-12-28 — OPEN SIGNUPS (deploy: VPS pull + restart; nothing changes until the admin flips it)
Admin › "Signups & invite codes": an Open signups switch + "close by itself after N new accounts" (0 = no
limit). auth.signup_status()/set_signup_open() keep settings/"signup" in the account store {open, cap, joined,
closed_reason: admin|cap}; reopening counts from zero; a cap at/under the count closes at once. signup(): a
usable invite always works (auth.invite_usable); otherwise open → account with joined_via "open" (counted, closes
at the cap); else the old invite errors. /api/signup: open signups without a usable invite are limited to
LANTERN_SIGNUPS_PER_IP (default 5) per address per hour (successful ones counted; a made-up invite can't dodge
it). GET/POST /api/admin/signup (admin only). /api/me `signup_open` → the sign-up form hides the invite box,
the toggle says "New here? Create an account", the landing line says "Open for testing" (#lp-access).
Tests: selftest test_open_signups (21); browser: the form in both states. Hand-checked in accounts mode: admin
opens with cap 10 → visitor signs up with no code → count shows 1 of 10 → admin closes; no page errors.

## Shipped 2026-12-27 — SUPPORT PAGE: NO MORE PERSONAL PAYPAL (deploy: VPS pull + restart)
The owner's PayPal.me link showed their real name. Removed it everywhere: /donate no longer has PayPal amount
buttons, the custom box or the QR image (static/paypal-qr.png deleted). The page now links wherever
`LANTERN_SUPPORT_URL` (in /etc/lantern.env) points — one "Support LANTERN on <site> →" button, the site named
from the address (Patreon, Ko-fi, SubscribeStar, Buy Me a Coffee, Liberapay, Open Collective, GitHub Sponsors,
PayPal; else the host; `LANTERN_SUPPORT_LABEL` overrides). Only http(s) addresses count; it's HTML-escaped.
Unset (the default now): the page says "Donations are paused for now", and /api/me's `support: false` hides the
Preferences Support row (#set-support, hidden in the HTML until the app shows it) and the ⌘K entry. Footers on
help/contact/terms still link /donate. sw.js cache → lantern-v2 so devices drop offline copies of the old page.
Tests: selftest test_support_page (13), browser "no Support button while donations aren't set up".
Owner decisions still open:
- Where donations go. Patreon's AI policy for adult creators bans AI-driven 18+ chatbots / "virtual girlfriend"
  experiences with user-generated content, so a Patreon for LANTERN risks removal. Ko-fi (NSFW is a label, AI
  not banned) is the closest fit on paper, paying out via Stripe rather than PayPal; check their guidelines first.
  To turn it on: append `LANTERN_SUPPORT_URL=https://…` to /etc/lantern.env and restart lantern.
  UPDATE 2026-12-27: the owner went with Patreon anyway: page "Lantern", patreon.com/The_Lantern_ (not yet
  published when last seen). Tiers drafted with pure-support perks only (dev logs, polls, name in thanks, VRM
  avatar commission discounts; never anything that unlocks LANTERN): Candle $5, Lantern Keeper $10, (optional
  Hearth $15), Bonfire $20, Lighthouse $30. Cover images (460×200): docs/patreon/, made by
  `node scripts/patreon_covers.js` (Playwright; @2x copies are gitignored, the script remakes them).
  WARNING: the owner had typed playlantern.world into Patreon's Custom domain. Its DNS records would point the
  site's domain at Patreon and take LANTERN (and the pod's script downloads) down. Told them to remove it; a
  subdomain like support.playlantern.world is the safe way if they want one.
  Switch-on command (after publishing; the blank echo guards a missing final newline in the env file):
  sudo -u lantern git -C /opt/lantern pull --ff-only && echo >> /etc/lantern.env &&
  echo LANTERN_SUPPORT_URL=https://www.patreon.com/The_Lantern_ >> /etc/lantern.env && systemctl restart lantern
- The repo is PUBLIC: the old PayPal handle (the owner's name) is still in git history, and the owner's own
  commits carry their personal Gmail as author. Fix = make the repo private (needs a VPS deploy key first, since
  the VPS pulls anonymously) or rewrite history (force-push; owner's explicit OK needed). Not done.

## Updated 2026-12-25 — "HOW LANTERN WORKS" GUIDE REWRITTEN (docs only; nothing to deploy for it)
docs/HOW_LANTERN_WORKS.md is now a current, general player guide (13 sections: what it is, core loop, good to
know, finding your way around, a story up close, making characters and worlds, voices + calls, check-ins + push,
memory, Preferences, safety, accounts + admin, under the hood); the old reviewer-only section is gone.
docs/HOW_LANTERN_WORKS.pdf (7 pages) is built from it by `python scripts/build_guide_pdf.py` (markdown package +
Playwright; the app's Google fonts, falling back to installed ones offline). Screenshots in docs/img/guide-*.jpg
come from `python scripts/guide_screenshots.py` (a throwaway app on the browser test's stand-in model; phone and
call shots on an emulated iPhone 13 with the stand-in mic). Edit the markdown, then rebuild the PDF. It describes
voice calls, so it matches the site once voice calls are deployed.
Also found while photographing: pop-up messages during a call covered Mute/End on phones → `body.in-call .toast`
now shows at the top (static/style.css; a pull is enough, the ?v= stamp is per request).

## Shipped 2026-12-25 — VOICE CALLS (NOT deployed yet: VPS pull + restart, then on the pod `pod_watchdog.sh restart tts`)
Talk to a character out loud. Phone button in the chat header (single-character stories; shown when
/api/tts/status says `calls`, i.e. RP_TTS_URL (or RP_STT_URL) is set, and the browser has getUserMedia +
AudioWorklet); also ⌘K "Call <name>".
- Pod: scripts/pod_tts_server.py `POST /transcribe` (Whisper `openai/whisper-large-v3-turbo` via the
  transformers that Chatterbox already brings; LANTERN_STT_MODEL; preloaded in a background thread;
  separate asyncio lock from synthesis). WAV read with stdlib `wave` + numpy (8/16/24/32-bit, 8–48 kHz,
  1–2 ch, ≤ 60 s, linear resample to 16 kHz); RMS < 0.003 → "" (Whisper invents words in silence);
  subtitle hallucinations ("thanks for watching", "subtitles by"…) → "". /health gains stt, stt_loaded,
  stt_error. LANTERN_STT=0 off. No new pip installs.
- Server: app/tts.py stt_url/stt_enabled/transcribe/stt_health. main.py `POST /api/stt?lang=xx` (raw WAV
  body, read capped at 2.2 MB → 413; 16-bit PCM 8–48 kHz, 0.2–60 s → else 400; one clip per 0.8 s per
  account → 429; never stored or logged) and `GET /api/call/ready` (probes the pod's /health: down →
  "pod_watchdog.sh status", no stt → "restart tts", for the operator; plain words for testers).
  ChatReq.voice / KeepPartialReq.voice: a send with voice (and not OOC) marks both lines `voice: true`,
  caps num_predict at VOICE_MAX_TOKENS=220 and inserts context.voice_instruction ("LIVE VOICE CALL …
  one to three short spoken sentences … no *actions*") before any director's note. New `_pod_error()`:
  the voice/image service errors (/api/tts, image generation, art queue) no longer show testers the
  pod's private address.
- Browser (static/app.js "voice calls", static/call-worklet.js, #call overlay in index.html, styles at
  the end of style.css): AudioContext made inside the tap (phones), mic with echo cancellation / noise
  suppression / AGC → AudioWorklet posts ~21 ms blocks → loudness detector (adaptive noise floor,
  start after 160 ms loud, end after 900 ms quiet, 300 ms pre-roll, 30 s max, < 350 ms ignored, 350 ms
  hold-off after each reply) → 16 kHz WAV (box filter) → /api/stt → chatAction("send", text, …, {voice,
  onToken, onSafety}) → reply sentences (no *actions*, no quote marks) queued as they stream, first one
  ASAP, 2 voice fetches ahead, played through the AudioContext; device voice if the pod fails one.
  Half duplex: not listening while they speak; tap the portrait to cut in (stops the voice and the
  stream; the partial reply is kept). Mute, End (toast with the length), Escape hangs up, focus kept in
  the dialog, wake lock, leaving the story ends the call. Crisis / age-hold during a call → the call
  ends so the card in the chat is seen (the reply still finishes). Chat shows a "Voice call" tag at the
  start of each run of call messages. 3 failed hearings in a row end the call with the reason.
  App lock: talking (a loud mic block) or a call state change counts as activity; if the lock
  engages anyway, the call ends first (no live mic behind the lock screen).
- Tests: selftest test_voice_calls (32: the pod's /transcribe with stand-in torch/chatterbox, /api/stt,
  /api/call/ready, call turns, plain words for testers); browser test call section (14) with
  Chromium's fake microphone fed a generated voice-like WAV (--use-file-for-fake-audio-capture …%noloop)
  and stand-in /health, /transcribe, /tts on the fake model server. 1095 + 176.
- UNTESTED for real: Whisper on the pod (no GPU / Hugging Face here), and phones. On iPhone, watch for the
  call's audio coming out of the earpiece instead of the speaker while the mic is on.

## Shipped 2026-12-25 — THE POD COMES BACK BY ITSELF AFTER A RESTART (LIVE 2026-12-25: site pulled, one-liner run on the
## pod; its status says "Pod restart: comes back by itself". Not yet seen through a real pod restart.)
- scripts/pod_watchdog.sh `start` now also: saves a copy of itself to $PERSIST (/workspace/lantern-pod/
  pod_watchdog.sh) and writes a marked block (`# >>> LANTERN pod watchdog >>>` … `<<<`) into
  /post_start.sh (LANTERN_BOOT_HOOK), keeping other content, one block only. RunPod's images run
  /post_start.sh from /start.sh at every start (the hook file is on the container disk, which an
  ordinary restart keeps — today's restart did). The block runs `bash <saved copy> boot` in the
  background → `cmd_boot`: curl the latest from $SITE (retries LANTERN_BOOT_RETRIES=6, `bash -n` check)
  and exec it with `start`, else `cmd_start` from the saved copy. Log: /workspace/lantern-pod/boot.log.
- Blank container (stopped + started): `ensure_tools` (first in check_all) reinstalls Tailscale
  (official install.sh) when missing AND an identity is saved on /workspace, and Ollama when missing AND
  $PERSIST/ollama.env exists; background, logs/install-<name>.log, at most every 30 min (marker
  $STATE/<name>.reinstall). LANTERN_REINSTALL=0 off. Status: "not installed here — reinstalling (…)".
- Status gains "Pod restart: comes back by itself (the pod runs /post_start.sh when it starts)", or
  "run the one-liner again afterwards (/start.sh doesn't run /post_start.sh on this pod)", or "…starting
  at boot is off". The image's start-up is detected by grepping /start.sh (LANTERN_START_SH) for the
  hook's file name. CONFIRMED on the real pod: its /start.sh runs /post_start.sh (status says so).
- selftest `test_pod_watchdog_boot` (15; real script, local stand-in site + fake installers); the old
  scratch Tailscale sandbox test still 12/12.

## 2026-12-24 — SITE DOWN (502) FOR ~40 MIN: the app kept running but stopped accepting connections
Likely cause: uvloop silently closed uvicorn's listening socket. Fix: run Python's own loop.
LIVE 2026-12-25 01:00 UTC (519ddc2 pulled; loop.conf applied): app 200, uvloop not loaded in the running
process, LimitNOFILE=65536, lantern-health.timer firing every minute.
- Evidence (VPS): up 14 days, disk 3%, RAM 6.7G free, pod reachable. Access log: the browser's minute
  poll of /api/models was answered up to 20:14:29, then nothing until the manual restart at 20:56:13; no
  error/traceback/exit line in between; 14 s CPU in 1.5 h. The check-in loop (90 s after start, then
  every 600 s; start 19:23:23) ran its 6th pass at ~20:14:55, inside that gap (earlier passes fine;
  unproven link). At 20:56:13 SIGTERM → "Deactivated successfully" in the same second: the event loop
  was alive with no in-flight connections, so the app wasn't blocked — nothing was reaching it.
- uvloop 0.23.0 handles/streamserver.pyx: a listen-callback error → `_fatal_error` → `self._close()`
  (the listening socket) and, for OSError, NO log. Process stays up, site 502s forever. Experiments
  (scratch, not in CI): fds flat with the pod up; ~1 fd per failed /api/models while the pod refuses
  connections, reclaimed by GC; plain EMFILE is survived by libuv's emfile trick; the stdlib asyncio
  loop logs "Too many open files" and keeps accepting. Which accept error hit at 20:15 is unknown.
- Fixes: deploy/lantern.service `--loop asyncio` + `LimitNOFILE=65536` (VPS: drop-in
  /etc/systemd/system/lantern.service.d/loop.conf with `Environment=UVICORN_LOOP=asyncio` +
  `LimitNOFILE=65536` — uvicorn's CLI reads UVICORN_* env); run.py `loop="asyncio"`; earlier: drop-in
  restart.conf `Restart=always` + `StartLimitIntervalSec=0` (APPLIED); faulthandler (SIGUSR1 → all
  stacks to the journal); deploy/lantern-health.sh + timer (INSTALLED 21:42; every minute curl
  http://127.0.0.1:8000/, two misses 20 s apart → logs listening state from `ss` + open-file count,
  SIGUSR1, SIGKILL, restart; leaves inactive or < 90 s old apps alone). selftest `test_health_check` (12).
- If it recurs: `journalctl -t lantern-health` (when + listening state: no LISTEN line = socket closed;
  big first number = connections queued), then `journalctl -u lantern | grep -B2 -A30 'most recent call
  first'` (stacks) and, with the asyncio loop, any accept error is now in the app log.
- Flake seen once locally: browser test "cloned-voice 🔊 posts to /api/tts" (then a timeout); passed on rerun.

## Shipped 2026-12-24 — HOME BANNER SHOWS THE WHOLE PICTURE ON BIG SCREENS (LIVE: pulled with 65ee295; owner hasn't confirmed the look yet)
The owner's "fix the banner" meant the Home hero art, not the offline warning (that got fixed too, see below).
On a 4K screen at 100% the hero was ~3500x300 px (11:1) while static/banner.jpg is 2388x520 (4.6:1), so
`cover` showed a thin middle strip (lantern top + castle cut off). Now `.home-hero-wrap` (renderHub wraps the
hero; `container-type: inline-size`) lets `.home-hero` use min-height: max(300px, min(100cqw*520/2388, 75vh))
(vw fallback first): the hero grows with its width to the picture's shape. Measured: 4K 3592x782 = exact,
2560x1440 2312x503 = exact, laptop 1192x306 and phone unchanged. `.home-hero + .home-sec` margin rule moved
to `.home-hero-wrap + .home-sec`. Browser checks (2; 162 total). Static files only: a pull is enough (index.html
stamps ?v= from the files' mtimes on every request).

## Shipped 2026-12-24 — AI-OFFLINE WORDING FOR TESTERS (LIVE 2026-12-24; CI all 5 jobs green on 39e9594)
- Banner (`renderOfflineBanner`, index.html `#ollama-banner-text` + static `#retry-ollama`): single-user mode
  keeps "install Ollama / ollama serve"; a hosted admin gets "The server can't reach the AI. Check the pod and
  Tailscale (bash /root/lantern-pod/pod_watchdog.sh status)"; testers get "The storyteller is offline right now.
  Your stories are safe, and chats will work again soon. Try again". Status card / Preferences › Model follow
  the same split ("Offline · back soon", "Not ready yet").
- Server `_is_operator()` (single-user mode or role admin) → `_backend_error`: testers get "The storyteller is
  offline right now. Try again in a little while." instead of "Could not reach Ollama at http://100.109.84.121…
  (exception)" — that leaked the pod's private Tailscale address. The character generator + creator (draft,
  field) now use `_backend_error` too.
- Tests: selftest `test_offline_wording` (4; 1036 total), browser banner checks (3; 160 total).
- Ops note: run git on the VPS as the repo's owner (`sudo -u lantern git -C /opt/lantern …`); as root it stops
  with "detected dubious ownership". Don't add a root safe.directory exception; it isn't needed.

## 2026-12-24 — POD RESTART TOOK THE AI OFFLINE → the watchdog now runs Tailscale (LIVE 2026-12-24: status shows Ollama, TTS, SD up + Tailscale connected)
Deploy: `ssh root@162.35.163.253 "cd /opt/lantern && sudo -u lantern git pull"` (the site serves
scripts/pod_watchdog.sh from disk; no restart needed), then on the pod re-run
`curl -fsS https://playlantern.world/pod/pod_watchdog.sh | bash`.
- What happened: the pod restarted; RunPod has no systemd, so tailscaled didn't come back and the VPS lost
  Ollama/TTS/SD (banner "Can't reach Ollama"). Fixed by hand: `tailscaled --tun=userspace-networking
  --state=/var/lib/tailscale/tailscaled.state` (the identity survived on the container disk, so it rejoined
  as lantern-pod at the same address; nothing changed on the VPS).
- scripts/pod_watchdog.sh `check_tailscale` (every pass, before the services): tailscaled not answering AND
  no tailscaled process → start it (setsid, userspace networking, 8>&- so it never holds the watchdog lock)
  with its identity at /workspace/lantern-pod/tailscale/tailscaled.state (on the network volume; copied once
  from /var/lib/tailscale, and a hand-started daemon's state is re-copied whenever newer). No identity →
  TS_AUTHKEY (+ TS_HOSTNAME, default lantern-pod) signs in, else `status` says to run `tailscale up
  --hostname=lantern-pod`. LANTERN_TAILSCALE=0 opts out. `status` gains a Tailscale line (connected + IP /
  signed out / not running / not installed). Also fixed the "grep: binary file matches" noise in `status`
  (last_line: tr -d '\000' + grep -a; pip progress bars in the SD log).
- Tested in a sandbox with stand-in tailscale/tailscaled (12 checks, scratchpad, not in CI): start + copy,
  no second daemon, lock not inherited, identity refresh, status lines, opt-out, restart on the saved
  identity, binary log. Not testable here: the real tailscaled on the pod.
- Confirmed on the pod: the copy landed in /workspace/lantern-pod/tailscale/tailscaled.state (2742 B). RunPod's
  /workspace network volume ignores Unix permissions (files show nobody:nogroup, rw-rw-rw-), so chmod 600 is
  a no-op there: the pod's Tailscale keys are readable by anything with that volume (the owner's own pods /
  RunPod account). Low risk; if the pod is ever retired, remove `lantern-pod` in the Tailscale admin console.
  Follow-up (4dc1992 → next commit): the copy goes through a temp file + rename (never half-written) and
  chmod is best effort. Rides along with the next VPS pull; nothing to re-run now.

## Shipped 2026-12-24 — PHONE NOTIFICATIONS / WEB PUSH (LIVE 2026-12-24; CI all 5 jobs green on 50c39d3)
Deploy: `ssh root@162.35.163.253 "cd /opt/lantern && sudo -u lantern git pull && sudo -u lantern bash
deploy/setup.sh && sudo systemctl restart lantern"`. setup.sh installs `cryptography` (requirements.txt).
Without it: webpush.AVAILABLE False → /api/push/key enabled:false → the UI falls back to in-tab notifications.
- **app/webpush.py**: RFC 8030 + 8291 (aes128gcm: ECDH P-256, HKDF-SHA-256, AES-128-GCM) + 8292 (VAPID ES256
  JWT, 1 h, aud = push origin, sub = https://<site host>, never an email) with `cryptography` + httpx only.
  Verified byte for byte against RFC 8291's worked example (in selftest) and cross-checked with http-ece
  (pywebpush's library) decrypting our output. Algorithms are fixed by the standard (browsers make P-256
  keys; push services take only ES256) — a security hook flagged P-256/SHA-256; can't change without
  breaking delivery. Endpoints limited to real push services (fcm.googleapis.com, Mozilla, web.push.apple.com,
  *.notify.windows.com) → no SSRF; `EXTRA_HOSTS` is a test-only escape hatch (plain http allowed there).
- **Server** main.py: VAPID pair made on first use in the account store ("push","vapid"); env
  LANTERN_VAPID_PRIVATE/PUBLIC override. Subscriptions per account in collection `push_subs` (storage
  *_push_sub; wiped by purge_scope; not in the data export), id = sha256(endpoint)[:32], ≤10 devices
  (oldest dropped), label from the User-Agent ("Android · Chrome"). 404/410 → dropped; 5 failures → dropped.
  Endpoints: GET /api/push/key · POST /api/push/subscribe · POST /api/push/unsubscribe · GET /api/push/devices
  · DELETE /api/push/devices/{id} · POST /api/push/test (rate-limited). Automatic check-ins push to every
  device (Topic "checkin", TTL 1 day); "Try one now" doesn't. Wording (`_checkin_push`): discreet tab title →
  "New message", no body/icon; else "<name> checked in" + "Tap to read it.", or the message itself only
  with prefs `push_preview` (default off) and no app lock.
- **UI** Preferences › Check-ins: "Notifications on this device" (push via PushManager; else in-tab fallback;
  iPhone/iPad not installed → "add to Home Screen" hint), "Show the message on the lock screen", "Send a
  test notification", device list with Remove. Opening LANTERN re-syncs the subscription (rotation, key
  change). In-tab notifications skip when this device has push. sw.js: `push` → showNotification (discreet:
  no icon), `pushsubscriptionchange` → resubscribe + POST, `notificationclick` → open the story.
- Tests: selftest `test_push` (24; 1032 total), browser suite push section (157 total: stubbed PushManager
  with a real device key + local push endpoint, server crypto real, decrypt on the "device"; the service
  worker shows a dispatched push; tapping a notification opens the story). Not testable here: delivery
  through the real push services (Google/Apple/Mozilla). First real test: Preferences › Check-ins →
  Notifications on this device → Send a test.
- CI note: the browser suite now runs on Playwright's FULL Chromium (`_detect_chrome` also looks in
  ~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome). Playwright's default headless browser is the
  "headless shell", where notification permission always reads "denied" (first CI run on c4e4f6b failed
  there); a guard check now says so plainly instead of timing out.

## Shipped 2026-12-24 — CHARACTER CHECK-INS (LIVE 2026-12-24; CI all 5 jobs green on 8ecb8df)
Opt-in (Preferences › Check-ins, off by default): after a quiet stretch a character sends one short
message, in character, into the story.
- **Rules** app/checkins.py (pure, tested without a model): single-character stories played since this
  shipped (`last_turn_at`, stamped on every chat commit except re-rolls of a check-in), not off the
  record, not paused (`checkins_off`: story ⋯ / meta), ≥3 of your own turns, played within 30 days. Due
  after a day / a few days / a week (`checkin_after`) + 0–3 h jitter. Never in quiet hours (`quiet_start`
  / `quiet_end` on your clock: `tz` = the browser's IANA name, `tz_offset` as fallback). Never twice
  without a reply (`last_checkin_at >= last_turn_at`). One a day per account (local date). Ones held
  overnight spread over 90 min after quiet hours end. A failed try backs off 2 h (`checkin_try_at`).
- **Writer** main.py `_write_checkin`: the story's own prompt (assemble_prompt: memory, summaries,
  lorebook, limits, adults-only rule) + `checkins.instruction` last (warm; no guilt, pleading or urgency;
  never "I suffered while you were away"; non-explicit, and content_allowed is forced off). 220 tokens,
  180 s timeout. Re-checks under the story lock (you came back meanwhile → dropped). Posted as an
  assistant message {checkin: true, at}; the story gets checkin_unread / last_checkin_at /
  checkin_preview. With the model unpinned, a story with no model borrows your latest story's. A story
  whose character was deleted is never picked.
- **Clock** `_checkins_tick` every 10 min (startup loop, first look after 90 s; RP_CHECKINS=0 stops it):
  every account (skips suspended and age-held), at most one message per account. Assumes ONE uvicorn
  worker (as deployed); more workers would double-send.
- **Endpoints** GET /api/checkins (unread, newest first) · POST /api/stories/{sid}/checkin/seen ·
  POST /api/checkins/now ("Try one now": skips the clock rules; rate-limited; 403 when held) ·
  PUT /api/stories/{sid}/meta {checkins_off} · prefs keys through /api/prefs.
- **Chat** swipe / regenerate / Skip this on a check-in re-asks for a check-in (its note goes before any
  director's note), keeps the label and time, skips the memory/bond/goal/summary hooks, and isn't a
  reply (no last_turn_at stamp). A real reply clears unread.
- **UI** Preferences › Check-ins (toggle, After, Quiet hours, Notify me while open, Try one now); Home
  "Checked in" cards (preview hidden with a discreet title); "New message" badge on story covers; gold
  dot on Stories (sidebar + phone tab); "(n)" in the tab title; "Checked in · time" tag in chat; story ⋯
  "Check-ins from this character". Polls /api/checkins every 4 min while visible (or always, when
  notifications are on); browser notifications go through the service worker (sw.js notificationclick
  opens the story; discreet → "New message", no icon or preview).
- **Not built**: real phone push while LANTERN is closed (Web Push needs VAPID keys + pywebpush + a pip
  install on the VPS; iOS only for an installed PWA). That's the natural next step if wanted.
- Tests: selftest `test_checkins` (43; 1008 total), browser suite check-ins section (150 total). The real
  model's check-in wording is untested (fake model only): try "Try one now" after deploying.

## Shipped 2026-12-24 — BETTER STORY COVERS (LIVE 2026-12-24; CI all 5 jobs green on 5375e75)
- **Place line**: before a cover is painted, `_cover_scene` (main.py) asks the story's model (the pinned
  one) to describe where the story opens in one line (houseart `COVER_SCENE_SYSTEM` /
  `cover_scene_messages`: scene + scenario + world + first 3 messages, ≤2,400 chars; 70 tokens,
  num_ctx 8192 like every background call, so Ollama doesn't reload). `clean_cover_scene` keeps only
  the place: short "Sure!/Scene:" preambles, the first real sentence only (a second is the model
  slipping into the story), no names, "your bedroom" → "bedroom", clauses with you/I/we/he/she or a
  person word dropped; <3 words = unusable. Timeout 45 s, any failure → the old first-sentence path.
  Saved on the story as `cover_scene`.
- **Imported stories get covers**: the newest 6 per import (`_IMPORT_MAX_COVERS`), if auto-art is on;
  results say so and point at Paint what's missing for the rest. A LANTERN story import adopts its
  cover (`_adopt_imported_cover`: copied to its own id's file when it's in this account, else the
  path is dropped so it isn't a broken image and gets painted; exporter's art marks dropped).
- **Preferences › Repaint covers** → `POST /api/art/repaint-covers`: the 12 most recent stories whose
  cover was painted here (`cover_auto` + an existing cover), with `force="auto"`: `_cover_open` lets a
  queued job replace only a still-painted cover, so a picture uploaded meanwhile is never painted over
  (force=True, the story's own Repaint, still replaces anything). Uploading or removing a cover now
  clears `cover_auto` / `cover_scene`. Story summaries carry `cover_auto`.
- Tests: selftest `test_better_covers` (24; 965 total); browser suite unchanged (140). The real
  model's place lines are untested (no pod access from the dev container): check a few new covers.

## Shipped 2026-12-24 — IMPORT FROM OTHER APPS (LIVE 2026-12-24; CI all 5 jobs green on 406b4ec)
`#/import` (index.html `#page-import`; app.js `renderImport` / `importScan` / `importCommit` / `bindImport`;
style.css "import from other apps"). Every import button now opens it (Characters › Import, Stories ›
Import, Preferences › Data, ⌘K, the empty state). Drop files → server lists what's inside → tick, choose
"Keep both / Replace yours" on name clashes and who each chat is with → Import → results with Open links.
- **Reader** app/importers.py (pure, size-capped: 25 MB/file, 60 MB/import, 300 zip entries, 5,000
  messages per chat — newest kept, 10 swipes). Characters: Tavern V1/V2/V3 PNG + JSON, CharX (card.json +
  embedded icon), Pygmalion JSON, Character.AI-style JSON (title → tagline, definition → example
  dialogue). Worlds: SillyTavern World Info, a card's character_book (own world item, `parent` = the card),
  NovelAI, Agnai, RisuAI. Chats: SillyTavern JSONL (+ Chub's {message} objects, exporters' `role` field
  — JanitorAI tools, CAI Tools' Tavern JSONL; hidden `is_system` notes left out), CAI Tools history JSON
  (one chat per history), Oobabooga, Agnai, KoboldAI Lite, RisuAI, LANTERN story export. Zips opened one
  level. Formats verified against SillyTavern's own importer source. Not supported: Character.AI's emailed
  data export (undocumented), Backyard AI (.byaf), plain text.
- **Endpoint** `POST /api/import` {files:[{name,data_b64}] ≤20, dry_run, picks:{key:{include,replace,links}}}.
  Dry run → items with `conflict` (your same-name character, most recently updated; or a LANTERN story
  whose original still exists) and `links` per chat speaker (batch:KEY / char:ID / new). Commit re-reads
  the same files (stateless, stable keys "<file>.<n>"). Rules: check_character on cards; worlds + chats
  scanned for minor-sexual terms (refused); your own "I'm 15" in an imported chat → `_minor_signal`
  ("imported chat", once). Never overwrites by surprise: default keep both; replace keeps memories, pin,
  voice, picture. One new character per unknown speaker name, shared by all its chats; group chats →
  group stories (member_ids, char_id per message). Card pictures saved as avatars (≤8 MB), else painted
  (≤8 per import, if auto-art). Stories: title "<names> · Mon YYYY", `imported` {from,file,at,messages};
  memory/bond/goal cursors left at 0 (they read only a recent window) and recall backfills 32/turn.
- **Fix** `_maybe_summarize`: a long gap is summarized from its newest stretch (≤60 messages, ≤24k chars)
  instead of the whole history in one 8k call (imports, or summaries dropped after an early edit).
- Old endpoints `/api/characters/import` (silent same-name overwrite) + `/api/stories/import` kept for API
  compatibility; the UI no longer uses them.
- Tests: selftest `test_importers` (51; 941 total), browser suite import section (140 total).

## Shipped 2026-12-23 — HOUSE ART STYLE A "CANDLELIT GLOW" (LIVE 2026-12-23; CI all 5 jobs green on 1a3da2b)
The owner picked style A from three Canva-made options (docs/art-style/: options.jpg, the A portrait +
cover references, README). app/houseart.py `STYLE_PORTRAIT` / `STYLE_COVER` rewritten to A: glowing
fantasy digital painting, candle-gold light + violet rim, full moon, floating lanterns, violet night
bokeh, purple and amber; covers "quiet and empty" (Turbo ignores negatives, so no-people is positive).
New: `est_tokens()` (cautious CLIP-token estimate, calibrated on 553 preset sentences against the real
tokenizer: low on 2, by 1) + `_fit()` — the looks / setting get only the room the head + style leave
(minus 8 for the adult framing), trimmed to a whole phrase, so the style is never cut off the end
(before, a detailed character already reached ~76 tokens). Real worst case now 63/75. Existing art is
not repainted (⋯ › Paint a new portrait / cover). selftest `test_house_style` (13; 890 total).
Not done (offered): IP-Adapter style lock on the pod. Known weak spot: covers use the first sentence of
the scenario, often second-person narration ("You arrived at…") rather than a place.

## Shipped 2026-12-23 — ONE-SENTENCE CHARACTER CREATOR (LIVE 2026-12-23; CI all 5 jobs green on 938dec0)
The spec's "Create a character" screen, replacing the long modal for new characters: `#/create`
(static/index.html `#page-create`; app.js `renderCreator` / `bindCreator` / `creatorDraft` /
`creatorWrite` / `creatorPaint` / `creatorSave`; style.css "one-sentence character creator").
- **Describe › Review › Polish.** One sentence (+ "Try:" idea chips, Ctrl+Enter) → "Write everything for
  me" drafts name, tagline, looks, age/gender/pronouns, profile, personality, scenario, 3 greetings,
  tags, a voice description and an emoji; then a preview portrait is painted if images are on. Every
  field has "Write for me" (+ Undo until edited); greetings page ‹ › with add/remove (max 6). The
  folded details hold Profile, Personality, Where stories start, Age/Gender/Pronouns, Looks, Voice
  (+ library voice picker when the TTS server has voices), World, Tags, Advanced (example dialogue,
  private notes). Live preview = the card (portrait, name, tagline, tags) + the greeting bubble;
  sticky on desktop, a compact card on top under 1040px. Sticky bottom bar: Start over (Undo),
  messages, Open full editor (creates, then opens the modal), Create character → their profile.
- **Draft kept** in localStorage `rp-creator:<user id>` (text only; the portrait stays in memory).
- **Entry points** now all open the creator: Characters › Create, Home › Add New Character, ⌘K "New
  character", the empty-state + new-story-picker CTAs (`openCreator()`). Editing still uses the modal.
- **Backend** app/creator.py (prompts, `clean_draft`/`clean_field`, `concept_problem`) + main.py
  `POST /api/creator/draft`, `/api/creator/field` (fields: name, tagline, greeting, appearance,
  description, personality, scenario, example_dialogue, tags, voice_hint, extra_notes),
  `/api/creator/portrait` (house style via `_guarded_png`, image rate limit; 503 without images, 403
  while held). Adults only, three layers: concepts describing a minor are refused before the model
  sees them; every prompt carries the adult rule; drafts/fields failing `safety.check_character` are
  withheld (502). An under-18 age from the model is dropped. "I'm 15" in the sentence → `_minor_signal`
  (where "creator"), once — not again on every field write; response `age_hold` → `showAgeHold()`.
- **Saves keep unsent fields** (`update_character`): a PUT that doesn't send a field keeps the stored
  value (sending it empty still clears). Before, the full editor wiped anything it didn't know
  (imported tags, avatar_v, art bookkeeping) — and would have wiped the creator's tagline/tags/looks.
- **New character fields**: `tagline` (cards + profile already read it), `appearance` (now in the
  prompt as "Appearance:", portraits paint it), `tags` (list), voice description → `speech_style`.
  Full editor gained Tagline, Looks and Tags inputs. `safety._CHAR_TEXT_FIELDS` + appearance,
  speech_style; `_char_text` also scans tags.
- Tests: selftest `test_creator` (49 checks; 877 total), browser suite creator section (131 total).

## Shipped 2026-12-23 — BROWSER TESTS PORTED TO THE REDESIGN (LIVE; CI all 5 jobs green on 2fec5ab)
tests/browser_test.py had failed since redesign step 1 (it drove the old sidebar), so the CI "Headless
browser test" job was red for steps 1-6. Ported to the new pages: 114 checks (was 111), every old
intent kept — sidebar lists → Home cast cards + Characters page; home button → `#nav [data-nav]`;
community modal → Community page; appearance popover / theme button → Preferences › Appearance;
backup button → Preferences › Data; shortcuts button → `?` + Preferences › Help; sidebar pins →
card ⋯ menus; tag bar → Stories `#story-tags .chip-btn`; memory / bond / objectives / ctx meter →
the Story panel (`#context-btn`); guided regenerate → message More actions › Rewrite with a note;
impersonate → + menu › Write my turn; `#messages.has-bg` → `#chat-art` background; mood → Story
settings. New checks: first-run welcome, nav reaches every page, `#/story/<id>` address, Worlds tabs,
Escape closes the Story panel, panel summary follows bond + goals, ⌘K. Helpers: `nav()`,
`story_menu()`, `open_panel()`, `menu_item()`. Two app bugs the port found, fixed in static/app.js:
Escape didn't close the Story panel drawer (keyboard users were stuck behind its scrim), and the
panel's summary went stale after saving the bond or changing goals from inside it.

## Shipped 2026-12-23 — SAFETY GAP: UNDER-18 SIGNAL, CONTENT POLICY, CSAM PROCEDURE (LIVE 2026-12-23)
The spec's last hard line: "a minor signal ends intimacy — if someone says they're under 18, the
account drops to non-sexual mode and lands in your review queue", plus a written content policy and
the NCMEC reporting steps.
- **Detection** `safety.detect_minor_signal(text, profile=False)`: FIRST-PERSON under-18 statements
  only ("I'm 15", "im 16f", "I'm a minor / under 18 / not 18 yet", "I'm almost 18", "my age is 15",
  "my character is 16", "I'm in 9th grade / high school / year 10", "doing my GCSEs", "I was born in
  2011"). `profile=True` (bios, personas) adds terse forms ("16 | she/her", "Age: 15", "Mia is a
  16-year-old"). Tuned for precision: "I'm 16 minutes away", "I'm 5'4", "I'm not 16", "I'm 17 again",
  "I'm not 18 anymore", "a high school teacher", narration about NPCs don't fire (see the test lists).
  `signal_excerpt` gives the admin the sentence, never the story.
- **Hold** `user["age_hold"]` (auth.set_age_hold / age_held), separate from `content_allowed`, so
  clearing restores whatever was approved. `_minor_signal()` (main.py; accounts mode only) runs on:
  chat send incl. OOC, the director's note, edits of the user's OWN messages, profile bio, persona
  save (a minor persona is also refused, 400). While held: `_content_allowed()` false; settings carry
  `age_hold` → `context.content_rules` forces level "nonsexual" (`safety.NONSEXUAL_RULE`, stricter
  than fade) — already for the reply that triggered it; every image 403s in `_guarded_png` (+
  `_need_images` for repaints, `_auto_art_on` false); 18+ community cards hidden from the list AND
  from clone-by-id (clone had no 18+ gate at all before — now gated for every unapproved account).
- **Review queue** shared `age_reviews` doc per user (≤20 signals, status open / kept / cleared /
  suspended, log). `/api/admin/safety` adds `age_reviews` + `open_age_reviews` (minor_signal events
  are kept out of the refused-image list). `POST /api/admin/age-reviews/{uid}` {action: clear | keep
  | suspend | reopen, note}. A new signal on a cleared account holds it again and reopens the review.
- **UI**: SSE `{"safety":"age_hold"}` → `#age-hold-card` (neutral wording, "Write to us", content
  policy); the done event carries `age_hold`; AI notice shows "Non-sexual (account under review)";
  Preferences intensity + the story's intensity picker locked with a note. Admin › Safety: "Age
  reviews" (excerpts with the trigger <mark>ed; ✓ clear, 🔒 keep, ⏸ suspend, ↺ reopen, 👁 peek) and an
  "If you find child sexual abuse material" steps panel; Testers list tags held accounts.
- **Content policy** `/content-policy` (static/content-policy.html): who it's for, allowed, never
  (zero tolerance), also not allowed, enforcement, reporting. Linked from safety.html (which also
  states the under-18 rule), terms.html §5 + footers, Preferences (Help, Platform rules row).
  Deliberately NOT decided for the owner: whether bestiality, incest and non-consent themes are
  allowed in fiction. The page is silent on them until the owner chooses.
- **CSAM procedure** docs/CSAM_REPORTING.md, checked against 18 U.S.C. § 2258A as of Dec 2026:
  report "as soon as reasonably possible" after actual knowledge; preserve the report's contents 1
  year (REPORT Act 2024) securely with limited access; register contact details with NCMEC
  (esp.ncmec.org) beforehand; share only with NCMEC / law enforcement ((g)(4)). Notes Senate Amendment
  7060 to H.R. 1520 (proposed 10 Dec 2026: 60-day deadline + fines; not law).
Tests: selftest `test_minor_signal` (54 checks — detection lists, hold flow, prompt rule, images,
cards/clone, admin actions, note / edit / persona / bio). Full selftest 828 ✅. Scratchpad
`shot_agehold.js` walkthrough (notice, locked prefs, admin queue, phone, policy page): ERRORS [].
(The CI browser-suite failure noted here at the time is fixed — see the next section.)
DEPLOYED 2026-12-23 (VPS pull + restart). Owner to-do: register LANTERN with NCMEC at
esp.ncmec.org before it's ever needed; decide the three open policy calls (bestiality, incest,
non-consent themes in fiction).

## Shipped 2026-12-23 — POD RELIABILITY (LIVE 2026-12-23: watchdog running on the pod, all 3 services up)
The safety floor + redesign steps 1-6 were deployed 2026-12-23 (VPS at 7a1f9e9; the pod's
SD server was restarted by hand and reports `"safety": true`). Then, for the pod:
- **`scripts/pod_watchdog.sh` rewritten.** The old one got stuck: the setup scripts end in
  `exec python server.py`, so `curl … | bash` never returned after the first relaunch. Now
  launches are backgrounded with `setsid` (own session, killable as a group, `8>&-` keeps the
  watchdog's flock out of services); per-service state in `/root/lantern-pod/` (pid, since,
  state up/starting/crashed, fails, crashes); a service still installing/loading is left alone;
  a once-up service failing `HANG_CHECKS` (3) checks in a row is killed (TERM → 20 s → KILL,
  plus orphan `ollama runner`s) and restarted; a crash during start-up backs off 1, 2, 4… min
  (max 15). Ollama is restarted with the `OLLAMA_*` env captured from `/proc/<pid>/environ` of
  the last running server (saved to `/workspace/lantern-pod/ollama.env`; the watchdog's own env
  wins; default `OLLAMA_HOST=0.0.0.0:11434`). Commands: `start` (default; detaches, re-running
  swaps in the latest version), `status`, `restart sd|tts|ollama|all`, `stop`, `run`, `once`
  (`WATCH=0`). One-liner: `curl -fsS https://playlantern.world/pod/pod_watchdog.sh | bash`.
  It only ever signals our own launch's process group and `svc_pids` (pgrep pattern AND
  /proc comm = `ollama` / `python*`), so a tmux server whose command line says "ollama serve"
  is never killed or mistaken for a running service.
- **Setup scripts hold a run lock** (`flock` on `/root/lantern-pod/{sd,tts}.lock`, fd 9 survives
  the `exec` into the server) → never two copies, whoever starts them.
- **`pod_sd_setup.sh` skips pip** when `$LIBS/.lantern-installed` matches the package list
  (`LANTERN_SD_REINSTALL=1` forces). Its old comment claimed torch was reused from the base
  image; `--target` implies `--ignore-installed`, so it always installs its own torch 2.16 +
  CUDA 13 (~3 GB, downloads in seconds). Left as is: switching to the base torch 2.6 risks
  incompatibility with current diffusers/transformers.
- **`pod_sd_server.py` fast start.** The 17-min load was the full-size fp32 SDXL-Turbo (~14 GB)
  read from /workspace (a network volume, ~13 MB/s). Now it loads `variant="fp16"` (~7 GB) and
  first copies those files (`_PIPE_FILES` patterns; CLIP: `model.safetensors` + configs) from
  the HF cache to `/root/lantern-sd/models` with 8 parallel 32 MB-slice readers (`_mirror`,
  `.part` files renamed only when every slice is done; reused until the container resets;
  needs 4 GB headroom). Fallbacks: local copy → cache fp16 → the old call. Logs copy MB/s +
  load time. NOT yet measured on the real volume: the first start after deploy downloads the
  fp16 files into /workspace once. The old fp32 files (~14 GB) still sit in
  /workspace/lantern-sd-cache; safe to delete later to save volume space.
Tests (scratchpad, not committed): end-to-end watchdog run with the REAL setup scripts and fake
servers/pip/ollama served from a local site (38 checks: no double launch during an 8 s load,
crash/hang/kill recovery, backoff, env replay, locks, start/stop/once, tmux-like decoys survive); stubbed unit tests of
`_mirror`/`_stage`/`_get_pipe`/`_get_checker` (27 checks). shellcheck clean.
DEPLOYED: VPS `git pull` (no restart needed: /pod/ serves files from disk), then on the pod the
one-liner. The SD server running now was started by hand with the old setup (no lock): fine,
the watchdog sees it up. Next on the owner's list: the 18+ safety gap (account says it's under
18 in chat → non-explicit + admin queue, plus content policy + CSAM reporting procedure docs).

## Shipped 2026-12-23 — REDESIGN STEP 6: ART + PHONES (LIVE 2026-12-23) — the redesign is complete
CSS: "Redesign step 6" block. No new env vars; the pod is unchanged (uses the existing SD
server via RP_IMG_URL). Deploy VPS as usual.
- **House art queue** (`app/houseart.py` prompts + `_paint` / `_art_request` / `_art_worker` in
  main.py): a portrait when a character is made (`POST /api/characters`, skip with `?paint=0`),
  a cover when a story starts (`POST /api/stories`, quick-starts) — plus the portrait of a
  portrait-less character when a story starts with them. One in-process queue (one GPU), jobs in
  order. Every image goes through `_guarded_png` (screen → log, adult framing, safety negatives,
  pod output check) — shared with the studio path. Prompts: subject first (SD reads ~77 tokens),
  no names, house style "painterly dark fantasy, violet night, candle-gold light"; covers are
  the opening setting with people in the negative. Docs carry `art_pending` (timestamp, stale
  after 15 min) and `art_error`; a job never paints over an image set meanwhile (unless a
  repaint). `avatar_v` / `cover_v` version new images (same path) and /avatars + /backgrounds
  are served `no-cache`. Repaint: `POST /api/characters/{cid}/portrait`, `POST /api/stories/
  {sid}/cover`; `POST /api/art/missing` (≤24 portraits + ≤12 covers). Pref `auto_art`
  (Preferences › Appearance › "Paint portraits and covers", default on). Tests run jobs inline
  with `LANTERN_ART_INLINE=1`.
- **No emoji placeholders**: `portraitHtml()` / `portraitArtUrl()` — characters without an
  image get a procedural portrait in the house style (night gradient, candle glow, silhouette
  with a gold rim, plus crown / hood / helm / witch hat / tricorn / ears / horns from their role).
  Used on cards, profile, Memory page, chat header + messages, scene mode, the new-story picker.
  Compact lists keep the emoji. "Painting…" shimmer while pending; `artWatch()` polls quietly
  until it lands (and swaps the open story's background). Characters page offers "Paint them"
  for missing portraits; card ⋯ "Paint a new portrait" / story ⋯ "Paint a new cover".
- **Phones** (`PHONE_MQ` = under 700px, or a sideways phone ≤950×500): every ⋯ / chat menu opens
  as a bottom sheet (`openSheet`; static menus are cloned by `sheetEntriesFrom`, rows press the
  real items); hold a message → its action sheet (`wireLongPress`, `openMsgSheet`); the composer
  rides above the keyboard (`wireKeyboard`: visualViewport → `--vvh`/`--vvtop` + `body.kb-open`,
  tabs hide while `body.typing`); 16px fields (no iOS zoom); `viewport-fit=cover` safe areas;
  `interactive-widget=resizes-content` for Chrome Android.
- **Tablets**: the sidebar collapses to icons from 700px to 1199px (was 821px) — iPad mini /
  iPad Air portrait now get the desktop layout instead of phone tabs; Home grids drop to 2/3
  columns and Preferences to one column under 940px.

## Shipped 2026-12-23 — REDESIGN STEP 5: PREFERENCES + MEMORY (LIVE 2026-12-23)
CSS: "Redesign step 5" block. No new env vars; deploy as usual (VPS, then pod — pod unchanged).
- **Preferences** (`renderPreferences`/`filterPrefs`): one group at a time from a left nav
  (chips on phones) — Appearance · Content & limits · Privacy & lock · Voice · Model ·
  Account · Data · Help — plus a search across every label + `data-keys` synonyms.
  Appearance adds story text size (`rp-story-size` → `--story-size`), Reduce motion
  (`rp-reduce-motion`), and message actions on hover (`rp-hover-actions`, off = always shown).
  Account ends with Sign out + **Delete account** (password + type DELETE).
- **Content & limits** (`app/userprefs.py`, `GET/PUT /api/prefs`, SQLite `user_prefs` doc,
  scoped): intensity fade/suggestive/explicit (capped at suggestive unless the admin approved
  the account — replaces the old content-off rule, same "non-explicit" wording), lines / veils /
  ask-first (account-wide; a story's own ADD to them, never replace), pacing, blur 18+ art (on by
  default), platform rules shown locked. Sent every turn via `settings["account_prefs"]` →
  `context.story_limits_line` + `INTENSITY_RULES` / `PACING_RULES`. Stories gain `intensity`,
  `pacing`, `ask_first` (story settings) — the chat notice shows "your limits are on · Explicit ·
  Slow burn · off the record".
- **Privacy & lock**: **app lock** = PIN (4–8 digits, PBKDF2-hashed on the user doc:
  `lock_pin_hash/salt`, `lock_idle` 1/5/15/60 min). Server-enforced in the `_gate` middleware:
  a locked session gets 423 on everything but `/api/lock/unlock|engage` (and `/api/me` says
  `lock.locked` without naming the user). Sessions lock when idle past the time (`seen` on the
  session doc) or when the page says so (idle timer, panic, Lock now); 5 wrong PINs → 30 s pause,
  10 → that session is signed out. Setting/changing/turning off needs the password. Passkey /
  face unlock NOT built (follow-up). **Privacy cover**: blank screen on tab hide; panic = Esc
  twice, or double-tap the top-right corner on phones (page-level listener, no overlay).
  **Discreet tab title** ("Notes" + neutral favicon, from first paint). **Off the record**
  (story `off_record`; ⋯ menu, story settings, story cards): no memory extraction, no chapter
  save, kept out of world/vault exports. "Privacy in plain words" + **Export everything**.
- **Export everything** = `/api/backup` extended: README, transcripts/*.md, memories/*.md per
  character, preferences.json, account.json (no hashes), + gallery docs and generated images.
- **Delete account**: `POST /api/account/delete` → `social.purge_user` (follows, blocks,
  favorites, notifications, published cards), `storage.purge_scope(uid)` (every scoped doc +
  data/users/<uid>/), profile photo, `auth.delete_user`. Refuses the only admin. Safety records
  (reports, refused image requests) are kept on purpose.
- **Memory page** `#/memory/<characterId>` (`renderMemoryPage`, `mp-` classes): search, Add
  memory (every story / one story, pin), tabs Pinned · Facts · Timeline · Relationship · Goals,
  sections Promises & threads / About you / About {name} / The world (`memory.classify`), pin,
  edit, forget with a 6-second inline Undo. Side: recalled in the last reply, bond (+ week
  change, sparkline in the tab), memory size. API: `GET/POST/PATCH /api/characters/{cid}/memory`
  + `POST …/memory/forget` — copies of a fact in several banks (auto-capture saves to both the
  story and the character) merge by normalized text and every edit/pin/forget hits all copies.
- **Recall spark** (`app/recall.py`): after each reply, which sent memories it actually used
  (≥2 shared distinctive word stems; names/filler/stopwords ignored) + which RAG moments it
  drew on (≥3 shared words the user didn't type). Stored per swipe (`m.recalls`, `m.recall` =
  the shown one); chat shows "✦ 2 memories" → popover → "Open Caelan's memory".
- Memory caps raised to runaway guards (story 5000 / character 8000) — nothing is forgotten
  unless the user chooses; only the newest + pinned that fit the budget are sent each turn.
  `/api/characters` (list) no longer carries `memories` (adds `memory_count`).
- 18+ art blur: community cards marked 18+, and portraits/scene covers of characters with an
  Intimate section; first tap reveals.

## Shipped 2026-12-23 — REDESIGN STEP 4: LIBRARY PAGES (LIVE 2026-12-23)
Stories, Characters (+ profile) and Worlds are real library pages; everything the old
sidebar held is two clicks away or one ⌘K search. CSS: "Redesign step 4" block.
- **Stories** (`renderStories`/`filterStories`): the Home cover cards in a grid; search
  (title, character, tags), chips (All · ★ Favorites · tags), World / Character / Sort
  (last played, title, most messages, oldest — saved in `rp-story-sort`); pinned stay on
  top. ⋯ or right-click: continue, pin, favorite, rename, edit tags, export, transcript,
  delete. **New story** picker modal (`openNewStory`): search your cast → start; group
  scene / create / quick-starts. Empty + no-results states say why and offer one action;
  quick-starts sit above the grid while you have < 4 stories.
- **Characters**: tabs with counts (Characters · Personas · Groups), search, portrait cards
  (pinned first, then recently played) with ⋯: start chat, profile, edit, **duplicate**
  (`POST /api/characters/{cid}/duplicate` — own portrait file; memories/pins stay),
  export, share to Community, pin, delete. Persona + group cards (`libCard`).
- **Profile**: ⋯ menu, and "What {name} remembers" — bond from the latest story + up to
  3 memories (pinned first) + "Open their memory" (opens that story + its memory modal via
  `state.afterOpen`).
- **Worlds**: tabs reordered to Worlds · Places · Items (spec); world cards with
  illustrated covers + entry / character / story counts; places as cards in a section per
  world; items keep folders + drag/drop; one search across all three.
- **Fix**: story summaries now include `world`, `lorebook_id`, `member_ids` — the world
  filter on Stories used to hide every story.
- ⌘K indexes personas, groups, worlds, places, items + "New story…", and ranks exact /
  prefix title matches first. Shared `openFloatMenu()` + `#card-menu` for card ⋯ menus.

## Shipped 2026-12-23 — REDESIGN STEP 3: CHAT (LIVE 2026-12-23)
Chat rebuilt to the owner's mockup (side-by-side at 1440px matches; the gaps are painted
scene art and the decorative sidebar castle — step 6). CSS: "Redesign step 3" block.
- **Header**: avatar with the live status dot (`#chat-dot`, follows the sidebar card) and
  name ✦ → the character's profile; tagline/role · traits + the AI label; four tools:
  📖 story panel (`#context-btn` → drawer, now holding the bond adjuster, context meter,
  Memory/Objectives), 🖼 scene art menu (Picture this moment / upload / remove / show art),
  sliders = story settings, ⋯ menu (scene mode, read aloud, branches, save chapter, export
  .json / transcript .md, edit character, delete story). Old IDs kept as menu items.
  Menus: `wireMenu()` — arrow keys, Home/End, Esc returns focus.
- **Messages**: EB Garamond 18/1.6, lavender italic *actions*, avatar only on the first of
  a run, violet user bubbles, `[fade to black: …]` / `* * *` render as scene breaks. Older
  messages: floating toolbar on hover/focus/tap; the latest reply keeps an inline row
  (‹ n/m ›, regenerate, read aloud, copy, edit, pin to memory, ⋯, **Skip this**).
  Skip this = guided regenerate with SKIP_NOTE, then offers to add to the story's lines.
  Edit on your latest line offers **Save & rerun**.
- **Composer**: ＋ menu (write my turn, continue, dice d20/d6/2d6/d100, use a story item),
  **OOC** toggle (one line to the narrator), quill = one-shot director's note (chip),
  🖼 picture this moment, Send ↔ Stop (box goes read-only, focus never drops).
- **Server**: `ChatReq.ooc` → OOC user line + reply stored with `ooc: true`, an
  out-of-character instruction, "(OOC)" prefix in later prompts, and OOC turns skip memory /
  bond / goals / summaries / chapter exports. Story `lines` / `veils` (StoryMeta, ≤2000
  chars, in Story settings) → `context.story_limits_line()` every turn; veils + the
  content-off rule cut away with `[fade to black]`. **Stop keeps the partial reply**:
  `POST /api/stories/{sid}/keep` (dedupes if the reply had finished).
- **States/a11y**: typing cue, "Waking the story model — about 30 seconds" when the model
  was asleep, errors stay on screen with Try again (draft restored), Jump to latest + smart
  autoscroll, `#messages` role=log (aria-live off, aria-busy while streaming) + `#chat-status`
  announcements, each message an article starting "Name:", 44px targets on touch,
  reduced motion. Scene art behind chats (`#chat-art`): scene image else the illustrated
  scene, blurred under a scrim; toggle in the scene-art menu + Preferences › Appearance.
- Author's note + mood moved into Story settings (top, with Lines / Veils). Toasts are
  neutral and sit above the composer.

## Shipped 2026-12-23 — REDESIGN STEP 2: HOME (LIVE 2026-12-23)
Home rebuilt to the owner's mockup (side-by-side at 1440px matches; the remaining gap is
painted cover art, which is step 6). All in app.js `renderHub()` + the "Redesign step 2"
block at the end of style.css.
- **Hero**: banner.jpg at near-full brightness, LANTERN wordmark + flourish + tagline, four
  live stats (line icons, dividers) that link to Stories / Characters / Worlds / Stories,
  search (opens ⌘K) and gear (Preferences) top-right. Light theme keeps a dark hero edge.
- **Continue your story**: the 4 most recent stories as cover cards (`coverCard()`), one
  action per card, the last-played one glows. Cover = the story's scene image, else an
  **illustrated scene** (`sceneSvg()` — castle / forest / mountains / town / sea / city,
  picked from the title, deterministic, cached SVG data URIs). Portraits are no longer used
  as covers (a cropped face in a wide card). Narrow cards shrink Continue to a ▶ button
  (container query).
- **Your Characters**: 4 most-recently-played as portrait cards (`castCard()`), first
  sentence as the tagline, Add New Character last. **Tap opens the profile**, not a chat.
- **Character profile** `#/character/<id>` (`renderCharProfile()`, nav = Characters):
  portrait, name, role · traits, chips, Start new chat / Continue latest / Edit / Hear their
  voice, About, Greeting with ‹ 1 of N › alternates ({{user}} = your display name), Your
  stories with X. ⌘K character entries open it too. Step 4 adds the ⋯ menu; step 5 memory.
- **Quick-starts** left Home: shown as illustrated cards on Home only for a brand-new user
  (no stories), and always on the Stories page ("Start something new").
- **Live AI card**: `/api/models` now returns `loaded` (Ollama `/api/ps`; None if Ollama
  can't say). Green "Running · model", amber "Asleep · wakes on your next message" (model
  not in memory) → "Waking up…" while the first reply loads, red "Offline". Polls every 60s
  while the tab is visible. Preferences › Model also shows image + voice server status.
- Refreshes repaint only the visible view (`renderLiveViews()`); sprite gained user/chat/
  play/arrow/plus/spark/monitor/back/pin/edit/sound icons and a real cog for ic-gear.

## Shipped 2026-12-23 — REDESIGN STEP 1: APP SHELL (LIVE 2026-12-23)
Spec: the "LANTERN redesign spec" artifact (research + wireframes + 6-step plan). Step 1 =
the shell; steps 2–6 (Home, Chat, Library pages, Preferences+Memory, Art+phones) to come,
each ending with side-by-side screenshots vs the owner's mockups before the next starts.
- **Labeled sidebar** `#nav` (replaces the icon rail + the 7-list sidebar): brand + "AI
  Roleplay Companion", Home/Stories/Characters/Worlds/Images/Community, Preferences, Admin
  (admins), live `#ai-status` card (→ Preferences › Model), account row (`#account-who` →
  `#account-menu`: profile, find people, invite, admin, log out) + 🔔 `#notif-btn`.
  Collapses to a 76px icon rail at 821–1199px; hidden on phones (bottom tabs + `#more-sheet`).
- **Pages + hash router** (`renderRoute`/`navigate`/`syncStoryRoute` in app.js): `#/home`,
  `#/stories`, `#/characters[/personas|/groups]`, `#/worlds[/items|/places]`, `#/images`
  (the old studio modal), `#/community` (the old modal), `#/preferences[/<group>]`,
  `#/story/<id>` (the chat, `#chat-pane`). Back/Forward + deep links work; leaving a story
  closes it (aborts a stream). All list/button IDs kept, so old wiring still works.
- **Header diet**: Home/Theme/Look/Community/Images/Help/Support/Shortcuts left the chat
  header (now nav, Preferences, ⌘K). Story tools stay until step 3.
- **Preferences page**: Appearance (theme seg + palette swatches), Voice (read-aloud switch,
  voice library), Model (status + `#model-select`), Account, Data, Help.
- **Tokens** (end of style.css): legacy vars (--bg/--panel/--text/--muted) re-pointed at the
  new ramp and stay the source of truth (palettes + light theme keep working); new aliases
  --surface-0..3, --ink/-2/-3, --line, --violet/-ink, spacing, radii, --font-ui (Inter),
  --font-display (Cormorant Garamond), --font-story (EB Garamond, for step 3).
- ⌘K reaches every page/tab/action + the open story's tools; cards are keyboard-reachable;
  card actions moved to a hover/focus toolbar.

## Shipped 2026-12-23 — SAFETY FLOOR (step 0 of the redesign plan; LIVE 2026-12-23)
All the platform rules live in **`app/safety.py`** (one place to audit). Suite green (662).
- **Image guardrails** — every generated image (avatar ✨, profile ✨, Image Studio) goes
  through `_generate_safe_image` in main.py: prompts screened for minor-coded terms (LANTERN
  draws NO minors, sexual or not) + real-person cues → **422 + logged** (admin sees them);
  people framed as adults ("adult, 25 years old"); safety negatives prepended. The pod
  (`scripts/pod_sd_server.py`) now runs a **CLIP output check** on every finished image →
  HTTP 451 → 422 + logged. Fails closed (503) if the checker can't load.
  Env on the pod: `LANTERN_SD_SAFETY` (default on), `LANTERN_SD_MINOR_THRESHOLD` (0.5),
  `LANTERN_SD_SAFETY_MODEL` (openai/clip-vit-large-patch14). Optional operator name
  blocklist: `data/safety_blocklist.txt` (one term per line).
- **Adults-only rule** — `safety.PLATFORM_RULE` is appended to EVERY system prompt (in
  `context.build_system_block`, so card overrides can't drop it). Characters: no numeric
  age < 18; an Intimate section needs an adult age (number ≥ 18 or adult/ageless/
  immortal/ancient); minor-sexualising terms refused. Enforced on create/update/import,
  community publish AND clone. ⚠️ Existing intimate characters with no age can't be
  re-saved until an age is set (chat still works; the message says exactly what to do).
- **AI notice + crisis protocol** (NY GBL Art. 47 / CA SB 243) — "AI" chip in the chat
  header, a notice at the top of every story (+ "may not be suitable for minors"), a
  reminder every 3h of continuous chatting (sessionStorage). The USER's own words are
  checked (`safety.detect_crisis`, intent-shaped phrases); on a hit the SSE stream emits
  `{"safety":"crisis"}` → a gentle card (988 · text HOME to 741741 · findahelpline.com),
  a one-turn "Safety note" system message, and ONLY an anonymous monthly count
  (`_shared_safety_stats`). "I'm okay" sends `crisis_quiet` for the session.
- **Public `/safety` page** — publishes the protocol, the hard lines, and the **TAKE IT
  DOWN Act** removal form → `POST /api/takedown` (open, rate-limited, honeypot).
- **Admin → Safety** (top of the Admin modal) — removal requests with a 48-hour clock;
  🗑 removes a LANTERN image link (/images/, /avatars/, /pfp/) + every byte-identical copy
  across all accounts (gallery docs + avatar links + profile photos cleaned up);
  resolve/reject/reopen with a log; refused image requests; crisis-card count; whether
  the pod's output check is on.
**Deploy:** VPS first (usual pull + restart), THEN the pod — the pod setup fetches
`pod_sd_server.py` from the live site: stop the running SD server, then
`curl -s https://playlantern.world/pod/pod_sd_setup.sh | bash` (first start downloads
CLIP ViT-L/14, ~1.7 GB, into the /workspace cache). Admin → Safety then reads "Image
output check: on".

## Shipped 2026-12-22 — UI OVERHAUL (research-led, 8 phases; LIVE 2026-12-23)
Full redesign toward the premium mockups, after web research on Character.AI /
SillyTavern / Marinara layouts. All committed/pushed to the branch; suite green
(601); each phase render-verified in dark mode. Also shipped: landing page +
cinematic lantern video bg, and the Image Studio (free-prompt gen + gallery).
- **P1 reading column** — chat capped to a centered ~900px band (not edge-to-edge).
- **P2 chat polish** — backdrop glow, lifted bubbles, legible italic actions, composer focus.
- **P3 context drawer** (`#context-panel`, 📑) — live HUD (Present/Bond/Mood/World/Goal) + tools; surfaces the memory/relationship moat.
- **P4 icon rail** (`#rail`) — replaces the 7-section sidebar; shows one category at a time (Chats/Cast/Worlds) via `setNavView` + `.nav-off`. Desktop only.
- **P5 hub** — story cover art falls back scene→portrait→hashed violet gradient; circular character portraits.
- **P6 scene mode** (`#scene-stage`, 🎬) — visual-novel view: big portrait + caption; hooked into renderMessages.
- **P7 mobile + PWA** — bottom tab bar (`#mobile-tabs`), sidebar-as-sheet, full-bleed chat, compact scrollable header; `manifest.webmanifest` + `sw.js` (served at `/` via new routes) + icons → installable. SW never caches `/api/*`, navigations network-first.
- **P8 polish** — ⌘K command palette (`#cmdk`), first-run welcome (`#welcome-modal`, localStorage `rp-welcomed`).
Deploy = the usual `git pull && restart` (all frontend + 2 tiny FastAPI routes).

## Shipped 2026-12-22 — big batch (LIVE)
A full feature + infra pass. All committed/pushed to `claude/roleplay-story-bot-v6twol`,
suite green (590 checks). Owner wanted everything built before deploying.
- **Social layer** (`app/social.py`): profiles (photo/bio/display name), follow/
  unfollow, favorites (stories + cards), block, hide-profile, user search, a
  notifications feed (follow/favorite/clone) with a 🔔 badge. Frontend: account bar
  🔔 👤 🔍 buttons + profile/edit/people/notifications modals.
- **Password reset**: self-serve change + admin reset (closes the iPhone-lockout gap).
- **Report-a-user** + admin moderation queue; **report/follow spam limits**
  (`_spam_limited`); **community maturity gate** (18+ cards hidden unless the viewer
  is admin-approved `content_allowed`).
- **Explore/trending** community browser: search + sort (trending/new/cloned) + genre.
- **Image generation** (`app/images.py` + `scripts/pod_sd_server.py` + `pod_sd_setup.sh`):
  Stable Diffusion on the SAME pod, reached over Tailscale like TTS. Dormant unless
  `RP_IMG_URL` set. ✨ Generate buttons on character avatars + profile photos.
- **⚠️ STORAGE IS NOW SQLITE** (`app/storage.py`): all documents live in
  `data/lantern.db` (one `docs` table keyed by collection/scope/id). Media + RAG
  vectors stay as files. Public storage API unchanged. Legacy per-doc *.json imports
  **automatically & non-destructively** on startup (`migrate_json_to_sqlite()` via
  `seed_presets()`), guarded by a sentinel; old JSON files are left in place.
- **Backups + pod resilience**: `scripts/backup_lantern.sh` (online SQLite snapshot +
  media, rotated), `restore_lantern.sh`, `pod_watchdog.sh`. See
  `docs/BACKUPS_AND_RESILIENCE.md`.

### DEPLOY CHECKLIST for this batch (owner, on Windows PowerShell)
1. App: `ssh root@162.35.163.253 "cd /opt/lantern && sudo -u lantern git pull && sudo systemctl restart lantern"` → hard-refresh. SQLite migration runs itself on restart.
2. Image gen (optional): on the POD `curl -s https://playlantern.world/pod/pod_sd_setup.sh | bash`; then add `RP_IMG_URL=http://100.109.84.121:5006` to `/etc/lantern.env` and restart lantern. First gen downloads the SD model once (shares the A6000 — watch `nvidia-smi`).
3. Backups (recommended): add the cron/systemd timer from `docs/BACKUPS_AND_RESILIENCE.md`, and copy archives off-box.
4. Pod watchdog (optional): run `pod_watchdog.sh` in tmux on the pod.

## Shipped 2026-12-18 — cloned voices (Chatterbox GPU TTS)  [LIVE 2026-12-19 ✅]
Per-character expressive voice cloning, fully local. The voice model (Chatterbox,
MIT) runs on the SAME RunPod A6000 as the LLM and is reached over Tailscale like
Ollama; no content filter (reads NSFW fine). Owner chose cloning over Piper/edge.
- `app/tts.py` — httpx client to the pod; dormant unless `RP_TTS_URL` set.
  `enabled()`, `clamp_text()` (4000-char cap), `synthesize(text, ref_bytes, ref_ext,
  exaggeration, cfg_weight)`, `health()`.
- Endpoints (main.py): `GET /api/tts/status` → {enabled}; `POST /api/tts`
  ({text, character_id}) → streams audio/wav, 502 when the pod is down so the client
  falls back; `POST/DELETE /api/characters/{cid}/voice` (upload/clear a reference
  clip, ≤10 MB, wav/mp3/m4a/ogg/flac/webm); `GET /voices/{name}` (scoped serve);
  `GET /pod/{name}` (serves the two pod scripts, whitelisted, non-secret).
- Character gains `voice_sample` (servable path; preserved on profile save like
  avatar_image). Storage: per-user `VOICES_DIR` (data/voices).
- Pod service: `scripts/pod_tts_server.py` (FastAPI + Chatterbox, /health + /tts,
  single-GPU asyncio lock, ref cached by content hash) + `scripts/pod_tts_setup.sh`
  (installs into /workspace, curls the server from the site, runs on :5005).
- Frontend: `speak(text, btnEl, charId)` gained a server path (fetch /api/tts → play
  WAV via Audio; ⏳/⏹ states; click-again stops; blob cache; browser-voice fallback
  if the pod is unreachable). Settings `#s-tts-server` toggle ("Use my server's
  cloned voices", `rp_tts_server` pref, default on when available). Char editor
  "Voice (read-aloud)" upload/preview/clear. Status probed once at init →
  `state.ttsServer`.
Tests: selftest `test_tts_client` + integration (status, synth w/ mocked pod, NSFW
text passed VERBATIM, voice upload/serve/clear); browser_test (editor voice
controls, server toggle, stubbed 🔊 → /api/tts → Audio play/stop). Both suites green.

### LIVE as of 2026-12-19 — confirmed working on the pod (A6000, device=cuda).
Pod host 100.109.84.121; VPS /etc/lantern.env has RP_TTS_URL=http://100.109.84.121:5005.
Setup gotchas, now handled in scripts/pod_tts_setup.sh: RunPod's python is conda/system
(no venv — `python3 -m venv` produced no activate; we install into the system python
directly), and its torchvision is built for torch 2.8 while Chatterbox pins torch 2.6,
so the script uninstalls torchvision (else "operator torchvision::nms does not exist"
breaks the transformers import). HF model cache lands on /workspace (persists across
restarts). ON A POD RESTART: re-run `curl -s https://playlantern.world/pod/pod_tts_setup.sh | bash`
(pip installs reset with the container; the model itself is still cached, so it's quick).
VOICE LIBRARY (shipped 2026-12-19): reusable named voices. `voicelib` store + /api/voices
CRUD (create = name+clip, PUT rename/world/default with a single-default invariant, DELETE
removes the clip); clips reuse VOICES_DIR keyed by voice id. Character gained `voice_id`;
/api/tts resolves voice_id → legacy voice_sample → ⭐default → pod default (TtsReq.voice_id
drives previews). UI: char-editor Voice `<details>` → dropdown (+ "Use default") + ▶ preview
+ ＋Add + "Manage…" (#voices-modal: list, ⭐ default, rename, delete, add). Shared
_resetTtsBtn (data-idle) so ▶/🔊 buttons restore their own glyph. selftest + browser_test green.

### Original one-time steps
1. On the POD (GPU): `curl -s https://playlantern.world/pod/pod_tts_setup.sh | bash`
   — installs Chatterbox into /workspace, runs on :5005 (first run downloads ~2 GB).
   Add a Tailscale ACL for :5005 like :11434. Keep it running (tmux / pod startup).
2. On the VPS: add `RP_TTS_URL=http://<pod-host>:5005` to /etc/lantern.env (same host
   as OLLAMA_URL, port 5005), then `sudo systemctl restart lantern`.
3. In app: Settings → 🔊 Read aloud → tick "Use my server's cloned voices"; per
   character, upload a ~10s clip under "Voice (read-aloud)". 🔊 on a reply plays it.
Code deploy is the usual git pull + restart; the pod step is the extra bit.
Full steps: deploy/README.md §6.

## Shipped 2026-12-16 — bug sweep + 5 new features (all live)
Full bug sweep first (commits 48b9f3b, 8e49d7b, d8c2bfc, 730cbd4 — export dedup,
avatar XSS, lorebook macros, silent-save toasts, context-overflow cap, content-
toggle instruction, per-user chat lock, memory/RAG gates). Then 5 features:
- ✅ **Appearance / background switcher** — `🎨 Look` popover, `data-palette` token
  overrides in style.css (Candlelight/Abyssal/Ember/Verdant/Wasteland/Rosewood),
  saved in `rp-palette` localStorage, pre-painted. Orthogonal to light/dark. (4d33c4f)
- ✅ **Pre-made starters** — `presets/starters/*.json` + `app/starters.py`
  (list/get/instantiate), `GET /api/starters`, `POST /api/starters/{id}/start`,
  hub "✨ Quick starts" grid. Instantiate = character + world(lorebook) + items
  (+ optional persona), deduped by name, fresh story each time. (4ad3693)
- ✅ **Ashfall** — a Fallout-flavored starter (original proper nouns, public-safe):
  world + NPC (Deke) + items + editable player persona (Rae). Starters gained
  persona-seeding. Hand-off doc went to the owner (scratchpad). (80c36b1)
- ✅ **Import** — was ALREADY built (cards V1/V2/V3 + PNG + story JSON + backup);
  verified, not rebuilt.
- ✅ **Community sharing center** — `app/sharing.py` (build_payload/clone_payload),
  GLOBAL `storage.shared_*` store (data/_shared), endpoints `GET/POST /api/share`,
  `POST /api/share/{id}/clone|report`, `DELETE /api/share/{id}` (author/admin),
  admin `GET /api/admin/share` + `POST /api/admin/share/{id}/hide`. Frontend:
  `🌐 Community` browse/clone/report modal, `🌐 Share` publish dialog in the char
  editor (confirm-gate: no minors/illegal), admin "Shared cards" moderation.
  Author = username (never email); payload capped ~300KB. (e7e875f, 44a57ba)
Tests: selftest `test_starters`/`test_sharing`; browser_test covers palette,
quick-starts, and community publish/browse/clone. Both suites green.

## Shipped 2026-12-16 (later) — sidebar / organization overhaul (all live)
Owner flagged sidebar clutter as worlds×items×groups grow. Built all 4:
- ✅ **Collapsible sidebar sections** — every `.section-label[data-sec]` folds; state
  in `rp-collapsed` localStorage, reapplied on load (setupCollapsibles). (7f81a56)
- ✅ **World-filter consistency** — blank-world = global (shows everywhere), world-
  scoped shows only in its world, uniformly across stories/characters/personas/
  items/groups. Characters were strict before. Personas gained an optional World
  field (editor + filter + switcher). (7f81a56)
- ✅ **Item folders** — items gain an optional `folder`; sidebar groups them into
  collapsible "📁 Name (count)" collections (loose items first). Folder collapse in
  `rp-item-folders`. Editor has a Folder field w/ datalist. (d871f3f)
- ✅ **Per-story item inventory** — story.item_ids; context.scan_items gained
  `always_ids` (two-pass: attached-always first, then keyword-triggered). Story
  settings has an "Items in this story" checklist. Always injected regardless of
  world/mention. (bf07024)
Tests: selftest items-inventory cases; browser_test covers collapse, folders,
inventory picker. Both suites green.

## Shipped 2026-12-16 (later still) — Locations + item select-all (all live)
- ✅ **Item world-grouping + drag-and-drop** — Items sidebar auto-groups by world
  (collapsible, `rp-item-worlds`), folders within; drag an item onto a folder/world
  header or the "＋ new folder" drop zone (revealed while dragging). Story settings
  items picker got a Select all / Clear all. (fd0a5e6)
- ✅ **Locations (places)** — a full new component mirroring Items, for places a
  story happens in. Backend: data/locations store, Location model (+ atmosphere/
  lore/society fields), /api/locations CRUD, context.scan_locations (story.
  location_ids always-injected + keyword/world-filtered) → "[Places in this story]"
  block. Frontend: sidebar "Places" section (collapsible, world-grouped), rich
  editor modal (Basics/Atmosphere/Lore/Society, categorized type dropdown), and a
  "Places in this story" picker in story settings → story.location_ids. selftest
  test_locations + browser_test coverage. (locations backend + 6eb1ed8)

## Bedtime roadmap (set 2026-12-03) — 4 of 5 DONE
(1) donation page → PayPal ✅, (2) user agreement ✅ (and it's a real signup gate),
(3) help page ✅, (4) world-switcher UI ✅. Only (5) is left: move the Obsidian vault
onto the UGREEN NASync DXP2800 + 14TB when it arrives (~this week) — waits on hardware.

## Borrowed-ideas backlog — `docs/IDEAS.md`
From ~88 screenshots of My Spicy Vanilla's component system. Shipped so far:
- ✅ **Hard Limits** per character — absolute, always-on rules the AI can't break
  (context.py `hard_limits_line`, late depth-0 injection).
- ✅ **Richer character fields** — Role, Pronouns, Character type, Aliases,
  Abilities/Weaknesses/Motives/Fears, Tone, random-name dice.
- ✅ **Items component** — new sidebar box + editor with the full categorized type
  taxonomy; keyword-triggered, world-filtered `[ITEM]` cards (context.py
  `scan_items`), stored under data/items, CRUD at /api/items.
- ✅ **Relationships (v1)** — a character links to other characters/items with a
  free-text relation (`links` on Character; main.py `_resolve_links`/`_enrich_char`
  resolve names fresh; context.py `relationships_block` injects "[How X is
  connected …]"). Directional; editor section "🔗 Relationships".
- ✅ **Social Groups** — factions/families/guilds component (data/groups, CRUD at
  /api/groups) with character members; main.py `_resolve_groups` + context.py
  `groups_block` inject "[X's groups & allegiances …]" when a member writes.
  Sidebar "Groups" box + editor with a member checklist.

Next candidates (owner's pick): richer Locations (Theme 2), remaining Theme 3
(Appearance dropdowns + visibility toggles, Life Status), or a reciprocal/graph
view of relationships. See docs/IDEAS.md "Progress" + appendices.

## Contact form — admin inbox
Public /contact form → saved to the global store → Admin dashboard → Messages
(unread count, mark-read, reply-by-email, delete). Endpoints /api/contact +
/api/admin/contacts.

## RAG — DONE (2026-12-04)
`nomic-embed-text` is pulled on the RunPod pod — both models present, `/api/embed`
returns real vectors. In-chat long-memory recall is live; vault/world recall
activates automatically as the vault fills. No further action needed.

## Deploy
`cd /opt/lantern && sudo -u lantern git pull && sudo systemctl restart lantern`,
then hard-refresh. Branch: `claude/roleplay-story-bot-v6twol` (also the repo default).
