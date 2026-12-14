# Commas by meaning for a Pali text-to-speech voice

A TTS voice reads Pali. In a long run of words with no punctuation it runs the words together into what sounds like one
long word. Fix: put a comma (= a short pause) where the MEANING has a break. The text itself is not changed; the comma
only tells the voice where to pause. Too many commas sound choppy, so add only the ones the meaning needs.

Each input line: `id<TAB>word[0] word[1] ...` (a run of words with no punctuation inside). Answer: after which words
(their index numbers) a comma goes.

## Put a comma
- Between the items of an enumeration: parallel words in the same case/form, each a separate item:
  `ekantanibbidāya, virāgāya, nirodhāya, upasamāya, abhiññāya, sambodhāya, nibbānāya saṁvattanti`
  `samudayañca, atthaṅgamañca, assādañca, ādīnavañca, nissaraṇañca, yathābhūtaṁ nappajānanti`
  `sandiṭṭhiko, akāliko, ehipassiko, opaneyyiko, paccattaṁ veditabbo viññūhī`
- After the head of a phrase, before a list of its attributes:
  `rañño paccantimaṁ nagaraṁ, daḷhuddhāpaṁ, daḷhapākāratoraṇaṁ, chadvāraṁ` (a king's border city, | with strong
  embankments, | with strong ramparts and gates, | with six gates)
  `kāyassa adhivacanaṁ, mātāpettikasambhavassa, odanakummāsūpacayassa, ...`
- After a verb, before a list of its objects: `passeyya, sippisambukampi, sakkharakathalampi, macchagumbampi carantampi tiṭṭhantampi`
- After the last item of an enumeration when two or more words still follow (`nissaraṇañca, yathābhūtaṁ nappajānanti`;
  `abyāpajjena, pharitvā viharati`), but not before a single final verb (`sambodhāya, nibbānāya saṁvattanti`).
- Between clauses / at a clear syntactic break (a new subject, a new verb phrase) inside a long run.

## Never put a comma
- Inside a noun phrase: adjective/pronoun/number + its noun (`catunnaṁ dhātūnaṁ`, `mettāsahagatena cetasā`,
  `imesaṁ pañcannaṁ upādānakkhandhānaṁ`, `ariyo aṭṭhaṅgiko maggo`).
- Before an enclitic (vā, ca, pi, ti, kho, hi, nu, pana, me, te, su, ve) or after `na`.
- Between words that go together as one unit: verb + its single object (`yathābhūtaṁ pajānāti`), a pair that is one
  item (`bhāvitā bahulīkatā`, `macchagumbampi carantampi tiṭṭhantampi` = shoals of fish, moving and standing),
  a gerund + main verb (`pharitvā viharati`, `upasaṅkamitvā abhivādetvā`), name + epithet (`āyasmā sāriputto`).
- In a short run that reads fine as one breath (most 6-8 word runs with no list need NO comma at all).

## Output
One line per input line: `id<TAB>indices`, the word indices AFTER which a comma goes, comma-separated, ascending;
an empty field if none. Example: `0<TAB>2,3,4` for `rañño[0] paccantimaṁ[1] nagaraṁ[2] daḷhuddhāpaṁ[3] daḷhapākāratoraṇaṁ[4] chadvāraṁ[5]`.
Never an index of the last word.
