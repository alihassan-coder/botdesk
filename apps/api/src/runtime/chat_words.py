"""Words that mean something only in the chat they were written in (ADR 0065): "Looks good, send it", "do the second
one". A routine works from the words alone, so it would send a draft nobody saw. In English, German, Spanish, French
and Urdu (also in Latin letters), and the plainest ones of Japanese and Chinese.

Rather too many than too few: "Summarise my emails and send it to me" is refused too. An offer that's missed costs
nothing, a wrong one costs trust. What no list of words sees, `offer_signals` does by who wrote last."""

import re
from collections.abc import Sequence


def listed(words: str) -> frozenset[str]:
    return frozenset(words.split())


def _phrases(words: str) -> frozenset[tuple[str, ...]]:
    return frozenset(tuple(phrase.split()) for phrase in words.split(","))


# A message that opens with one of these answers something, or goes on from it. Without apostrophes and hyphens.
_ANSWERS = _phrases(
    # English
    "yes, yess, yeah, yea, ya, yep, yup, sure, ok, okay, okey, k, no, nope, nah, not, good, great, perfect, nice, "
    "fine, right, "
    "correct, exactly, cool, awesome, excellent, alright, all right, all good, agreed, approved, confirmed, done, "
    "thanks, thank, thx, of course, absolutely, definitely, lgtm, do it, do so, do that, go on, go ahead, go for, "
    "carry on, keep going, continue, proceed, next, now, then, and, but, also, so, or, instead, because, wait, stop, "
    "actually, just, only, better, shorter, longer, i agree, i like, b, c, d, +1, sounds, looks, lets, try, retry, "
    "redo, repeat, use, take, pick, choose, keep, leave, "
    # German
    "ja, jep, jo, jup, nein, nee, gut, super, prima, perfekt, passt, genau, richtig, klar, alles klar, alles gut, "
    "in ordnung, einverstanden, toll, schön, danke, mach das, mach es, mach weiter, weiter, und, aber, dann, jetzt, "
    "nun, auch, oder, stattdessen, doch, gern, gerne, natürlich, sicher, stimmt, freigegeben, nicht, nur, besser, "
    "kürzer, länger, los gehts, jawohl, nimm, nehmt, verwende, versuch, "
    # Spanish
    "sí, si, vale, claro, bien, muy bien, está bien, esta bien, perfecto, genial, excelente, correcto, exacto, "
    "adelante, de acuerdo, listo, hazlo, sigue, continúa, continua, gracias, y, pero, entonces, ahora, también, "
    "tambien, o, por supuesto, dale, buena, bueno, solo, sólo, mejor, "
    "venga, usa, elige, escoge, prueba, "
    # French
    "oui, ouais, non, daccord, très bien, tres bien, cest bon, cest bien, parfait, génial, excellent, exact, "
    "exactement, ça marche, ca marche, ça va, ca va, vasy, vas y, allezy, allez y, faisle, continuez, merci, et, "
    "mais, alors, maintenant, aussi, ou, bien sûr, entendu, voilà, validé, seulement, plutôt, "
    "allez, prends, utilise, choisis, garde, essaie, "
    # Urdu in Latin letters
    "haan, han, haa, ha, ji, jee, theek, thik, teek, tik, acha, accha, achha, acchha, bilkul, sahi, zabardast, "
    "behtareen, kar do, kardo, kar dein, kardein, karo, kr do, krdo, bhej do, bhejdo, bhej dein, chalo, jari, aage, "
    "agay, nahi, nahin, nai, aur, phir, lekin, magar, ab, shukriya, shukria, bas, sirf, bhej, bhejo, sab ko, "
    # Urdu
    "ہاں, جی, نہیں, ٹھیک, اچھا, بالکل, صحیح, زبردست, بہترین, کر دو, کر دیں, کردو, کردیں, بھیج دو, بھیج دیں, "
    "چلو, جاری, آگے, اور, پھر, لیکن, مگر, اب, شکریہ, اوکے, اوکی, بس, صرف, بھیج, سب کو"
)
_LONGEST = max(map(len, _ANSWERS))
_ANSWERS_BY_SIGN = re.compile(
    r"[\U0001f44d\U0001f44c\u2705\u2714\U0001f197\U0001f4af]"
    r"|^\W*(?:はい|うん|ええ|了解|いいね|いいです|大丈夫|続け|好|是|对|可以|继续|嗯)"
)

# What it's about was said before. Wherever they stand.
_POINTING = listed(
    # English. "above" and "below", "this" and "there" are further down: not with a number, a time, "is there".
    "it itself its itll itd them themselves they theyre theyve their theirs that thats thatll those these he hes "
    "she shes him her hers his one ones another else instead here latter former others rest same usual your yours "
    "draft drafts shorter longer "
    # German
    "es ihn ihm ihnen er ihr ihre ihren ihrem ihrer ihres dies davon dazu damit darin daran darauf dafür daraus "
    "darüber dabei dahin dort dorthin da hier oben unten beide beiden beides letztere letzteren erstere ersteren "
    "andere anderen anderer anderes jene jenen jener jenes selbe selben derselbe denselben dieselbe dieselben "
    "dasselbe gleiche gleichen dein deine deinen deinem deiner entwurf entwürfe kürzer länger "
    # Spanish
    "eso esa ese esos esas aquello aquel aquella aquellos aquellas ello ella ellos ellas él mismo misma mismos "
    "mismas otro otra otros otras ahí allí allá aquí arriba abajo resto demás borrador borradores "
    "escribiste hiciste dijiste encontraste mandaste enviaste propusiste preparaste mostraste sugeriste "
    # French
    "celui celle ceux celles cela ça ca ceci cest lui leur leurs elle elles eux autre autres même mêmes ci là ici "
    "dessus dessous brouillon brouillons "
    # Urdu in Latin letters
    "ye yeh wo woh voh isko usko inko unko isse usse isay usay isey usey ise inhe inhein inhen unhe unhein unhen "
    "usi isi "
    "iska iski iske uska uski uske inka inki inke unka unki unke yehi yahi wohi wahi yahan wahan aisa waisa tarah "
    "wala wali wale dusra dusri dusre doosra doosri doosre pehla pehli aapka aapki aapke apka apki apke aapne "
    "tumne tumhara tumhari tumhare "
    # Urdu
    "یہ وہ اسی انہی اسے اسکو انہیں انھیں یہی وہی یہاں وہاں دوسرا دوسری دوسرے پہلا پہلی والا والی والے ایسا ویسا "
    "اوپر باقی طرح ڈرافٹ"
)

_ENDS = r"\s*(?:[.,;:!?]|$)"
_A_TIME = (
    r"week|month|year|quarter|morning|afternoon|evening|weekend|coming|past|last|(?:mon|tues|wednes|thurs|fri|satur|"
    r"sun)day"
)
_POINTS_AT = re.compile(
    rf"""
    # English
      \bthis\b(?!\s(?:{_A_TIME})\b)
    | (?<!\bis\s)(?<!\bare\s)(?<!\bwas\s)(?<!\bwere\s)\bthere\b(?!'s|\s(?:is|are|was|were|any)\b)
    | \b(?:above|below)\b(?!\s\W?\d)
    | \bmore\b(?!\sthan\b)
    | \bthe\s(?:first|second|third|fourth|fifth|last|next|previous|other)\b
      (?={_ENDS}|\s(?:to|and|or|for|in|into|on|with|as|by|at|from|of|now|today|is|looks|sounds)\b)
    | \b(?:option|version|variante?|choice|suggestion|idea|opción|vorschlag|proposition|numm?er|number|punkt|point|
      punto)\s(?:\d\d?|[a-z]|one|two|three|four)\b
    | \byou(?:'ve|\shave|\sjust)*\s(?:wrote|written|said|made|found|sent|showed|shown|suggested|mentioned|drafted|
      proposed|listed|gave|given|told|did|asked|prepared|created)\b
    | \b(?:looks|sounds)\s(?:good|great|fine|perfect|right)\b | \b(?:sieht|klingt)\sgut\b | \bse\sve\sbien\b
    | \bas\sis\b | \b(?:as|like)\s(?:before|always|yesterday|last\s(?:time|week|month))\b
    # One thing without a word about which one: most likely what the bot just made
    | \bthe\s(?:post|text|summary|reply|answer|response|version|message|e-?mail|document|file|image|picture|link|
      results?|plan|change|changes|letter|report|newsletter|list|presentation|invoice|offer|quote|contract|design|page|
      article|note|task)\b
    | \b(?:den|die|das|der)\s(?:text|e-?mail|mail|nachricht|antwort|zusammenfassung|beitrag|version|variante|dokument|
      datei|bild|ergebnis|plan|bericht|newsletter|liste|rechnung|angebot)\b
    | \b(?:el|la|le)\s(?:texte?|texto|correo|mensaje|respuesta|resumen|publicación|versión|documento?|archivo|imagen|
      opción|resultado|plan|informe|boletín|lista|factura|e-?mail|mail|message|réponse|résumé|publication|version|fichier|
      résultat|rapport|newsletter|liste|facture)\b
    # Nothing at all between what to do and with whom
    | \b(?:send|forward|post|share|publish|show|archive|delete|move)\s(?:to|in|into|on|with|as|now|and)\b
    # German
    | \bdiese[rnms]?\b(?!\s(?:woche|wochenende|monats?|jahr|jahres|quartals?|morgen|tagen?)\b)
    | \b(?:das|die|der|den|dem)\b
      (?={_ENDS}|\s(?:an|in|im|ins|für|mit|von|vom|zu|zum|zur|auf|bei|nach|und|oder|heute|morgen|jetzt|noch|dann|weg|
      raus|ab|per|auch|so|nicht|mir|uns|bis|vor|aus|über|als|wie|fertig|allen?|jedem)\b)
    | \bdu\b[^.!?]*\bhast\b | \bmehr\b(?!\sals\b) | \bnoch\s(?:ein|mehr)
    | \bwie\s(?:immer|gestern|vorher|letzte[sn]?\s(?:mal|woche))\b
    # Spanish: "envíalo", "mándamelos", "enviarlo", "hazlo"
    | \b\w*[áéíóú]\w{{0,3}}[aei](?:me|te|se|nos)?l[oae]s?\b
    | \b\w{{2,}}(?:[aeií]r|[aáeé]ndo)(?:me|te|se|nos)?l[oa]s?\b
    | \b(?:envia|manda|haz|revisa|publica|borra|resume|escribe|pon|di|da|guarda|corrige|cambia|comparte|usa|sube|
      reenvia|traduce|ver|dar|ten|trae|lee|abre|cierra|prepara|termina)(?:me|te|se|nos)?l[oa]s?\b
    | \best[aeo]s?\b(?!\s(?:semana|mes|año|mañana|tarde|noche|trimestre|fin|lunes|martes|miércoles|jueves|viernes)\b)
    | \blo\b(?!\s(?:que|nuevo|más|mas|último|ultimo|importante)\b) | \bcomo\ssiempre\b
    | \b(?:el|la|los|las)\s(?:primer[oa]|segund[oa]|tercer[oa]|cuart[oa]|[úu]ltim[oa]|siguiente|anterior)s?\b
      (?={_ENDS}|\s(?:a|al|para|y|de|por|con|en)\b)
    | \btu\s(?:propuesta|respuesta|lista|idea|texto|resumen)\b
    # Spanish and French: an article without a word it belongs to ("envoie le à Sara", "los de ayer")
    | \b(?:el|la|los|las|le|les)\b
      (?={_ENDS}|\s(?:de|del|a|para|y|que|por|con|en|à|au|aux|pour|et|dans|sur|avec|par|maintenant|demain|aussi|moi|
      lui|tout)\b)
    # French
    | \w-(?:le|la|les|lui|leur|en|y|là|ça|ca|ci)\b | \bl'\w+(?:er|ir)\b | \bqu'(?:ils?|elles?)\b(?!\sy\sa\b)
    | (?<![-'\w])(?:ce|cet|cette|ces)\b
      (?!\s(?:matin|soir|midi|après|mois|semaine|année|trimestre|week|weekend|jours?|que|qui|lundi|mardi|mercredi|
      jeudi|vendredi)\b)
    | \b(?:le|la|les)\s(?:premi(?:er|ère)|deuxième|seconde?|troisième|derni(?:er|ère)|suivante?|précédente?)s?\b
      (?={_ENDS}|\s(?:à|a|au|aux|pour|et|de|dans|en|sur|avec|par)\b)
    | \btu\s(?:m'|l'|les\s|nous\s)?as\b | \b(?:ton|ta|votre)\s(?:proposition|réponse|liste|idée|texte|résumé)\b
    | \bcomme\sd'habitude\b
    # Urdu: "is ko", "is email ka", but not "is hafte" (this week)
    | \b(?:is|us|in|un)\s(?:ko|ka|ki|ke|kay|se|say|par|pe|mein|ne|liye)\b
    | \b(?:اس|ان)\b(?!\s(?:ہفتے|ہفتہ|مہینے|ماہ|سال|صبح|شام|وقت|باکس)\b) | \b(?:آپ|تم)\s(?:نے|کا|کی|کے)\b
    # Japanese and Chinese
    | これ | それ | あれ | この | その | あの | 同じ | さっき | 上記 | [它这那這] | 同样 | 上面 | 第[二三]个
    """,
    re.VERBOSE | re.IGNORECASE,
)
# In German a capital letter tells "das Postfach" and "die erste Rechnung" from "mach das weg" and "die erste", and
# the polite "Sie" from "sie".
_POINTS_AT_IN_SMALL_LETTERS = re.compile(
    r"\bsie\b|\bdas\s(?!\w+e\b)[a-zäöüß]|\b(?:erste|zweite|dritte|vierte|letzte|nächste)[nrsm]?\b(?!\s[A-ZÄÖÜ\d])"
)
_URDU_IN_LATIN_LETTERS = re.compile(
    r"\b(?:ka|ki|ko|mein|karo?|kardo|bhejo?|hai|hain|batao|banao|dikhao|dein)\b", re.IGNORECASE
)
_THIS_IN_URDU = re.compile(
    r"\b(?:is|us)\b(?!\s(?:haft[ea]y?|mahin[ea]|maheen[ea]|saal|subah|shaa?m|waqt|week|month|year)\b)", re.IGNORECASE
)


# "Works for me, send ...", "Los geht's! Schick ...": whatever the words, that's an answer and then what to do. Also
# "Mails, calendar and tasks: ...", which nobody misses.
_FIRST_A_FEW_WORDS = re.compile(r"^\s*\S+(?:\s\S+){0,2}(?<=[\w\"')][,.;:!\u2026\u060c\u061b\u06d4])\s")


# What goes out to somebody, or can't be taken back, wherever it stands in the request. Work that names one of these
# could send a draft that's in the chat. Not every such word has to be here: `offer_signals` also sees what was done.
_GIVES_AWAY = listed(
    # English
    "send sends resend forward email mail text message post repost publish share reply respond answer tweet announce "
    "invite notify remind tell call submit upload deploy release launch pay refund transfer charge order buy book "
    "reserve cancel delete remove archive unsubscribe sign approve merge "
    # German
    "schick schicke schickt sende sendet senden verschicke verschick versende leite leitet weiterleiten poste postet "
    "veröffentliche veröffentlicht teile teilt antworte antwortet beantworte sag sage informiere erinnere lade "
    "bezahle bezahl zahle zahl überweise überweis bestelle bestell buche buch storniere kündige lösche lösch entferne "
    # Spanish
    "envía envia enviar enviad manda mandar reenvía reenvia publica publicar comparte compartir responde responder "
    "contesta contestar avisa avisar invita recuerda paga pagar transfiere compra comprar reserva reservar cancela "
    "borra borrar elimina eliminar sube "
    # French
    "envoie envoyer envoyez renvoie transfère transférer transfere publie publier publiez poste poster partage "
    "partager réponds répondre répondez préviens invite rappelle paie paye payer payez achète acheter réserve "
    "réserver annule annuler supprime supprimer efface "
    # Urdu, in Latin letters and its own
    "bhej bhejo bhejdo bhejna bhejain bhejein dain jawab batao bata dalo post share ada delete "
    "بھیج بھیجو بھیجیں بھیجنا جواب بتا بتاؤ بتائیں پوسٹ شیئر ادا حذف"
)


def gives_away(words: Sequence[str]) -> bool:
    """`words`: those of a request, in small letters and without signs."""
    return not _GIVES_AWAY.isdisjoint(words)


def leans_on_the_chat(text: str, request: str, words: Sequence[str]) -> bool:
    """`request`: the `text` without its greeting. `words`: those of the request, in small letters and without signs."""
    if _ANSWERS_BY_SIGN.search(text) or any(tuple(words[:many]) in _ANSWERS for many in range(1, _LONGEST + 1)):
        return True
    if words and words[0].isdecimal() and len(words[0]) < 3:  # "2, and send ...": which one they chose
        return True
    if _FIRST_A_FEW_WORDS.search(request):
        return True
    if not _POINTING.isdisjoint(words) or _POINTS_AT.search(request) or _POINTS_AT_IN_SMALL_LETTERS.search(request):
        return True
    return bool(_URDU_IN_LATIN_LETTERS.search(request) and _THIS_IN_URDU.search(request))
