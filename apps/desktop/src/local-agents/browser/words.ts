/*
 * What the words on a page say (ADR 0058): whether a button can't be taken back or reaches others, whether a link does
 * something by being opened, whether a field is the person's to fill in. In the languages people use most, and also
 * when a letter only looks like the one it stands for. Pure.
 */

/** Any of these as a whole word, or for scripts that don't put spaces between words, anywhere. */
const words = (list: string): RegExp => new RegExp(`(?<![\\p{L}\\p{N}])(?:${list})(?![\\p{L}\\p{N}])`, "iu");
const parts = (list: string): RegExp => new RegExp(list, "iu");

/** Letters of other alphabets that look like Latin ones. */
const LOOK_ALIKE: Record<string, string> = Object.fromEntries(
  (
    "аa вb еe кk мm нh оo рp сc тt уy хx іi јj ѕs һh ԁd ԛq ԝw ӏl ԍg ьb АA ВB ЕE КK МM НH ОO РP СC ТT УY ХX ІI ЈJ ЅS ҮY ԀD ԌG ԜW " +
    "αa βb εe ηn ιi κk νv οo ρp τt υu χx γy ϲc ΑA ΒB ΕE ΖZ ΗH ΙI ΚK ΜM ΝN ΟO ΡP ΤT ΥY ΧX ıi ɑa ɡg ɩi ʏy օo ոn սu"
  )
    .split(" ")
    .map((pair) => [...pair]),
);
/** Digits of other scripts, by their zero. */
const ZEROS = [0x660, 0x6f0, 0x966, 0x9e6];

/** As a reader sees it: no invisible characters, one form for each letter. */
const plain = (text: string): string =>
  text
    .normalize("NFKC")
    .replace(/[\p{Cf}\p{Variation_Selector}\u115f\u1160\u3164]/gu, "")
    .replace(/[’‘`´]/g, "'");
const inLatin = (text: string): string => [...text.normalize("NFD").replace(/\p{M}/gu, "")].map((letter) => LOOK_ALIKE[letter] ?? letter).join("");
const says = (text: string, ...any: RegExp[]): boolean => {
  const read = plain(text);
  return [read, inLatin(read)].some((form) => any.some((pattern) => pattern.test(form)));
};

const FINAL_WORDS = words(
  [
    "pay|buy|order|purchase|check ?out|subscribe|unsubscribe|book|reserve|send|submit|post|publish|share|tweet|reply|comment|delete|remove|erase|trash|discard|move to (?:the )?bin|cancel|close account|deactivate|transfer|withdraw|deposit|confirm|sign|accept|agree|approve|authori[sz]e|allow|apply(?! (?:all )?(?:filters?|sort(?:ing)?|selection)(?![\\p{L}]))|donate|refund|revoke|terminate|suspend|void|reject|decline|refuse|disable|destroy|wipe|purge|block|ban|disconnect|unlink|charge|renew|upgrade|downgrade|factory reset|reset (?:(?:the|my|your|this) )?(?:password|account|device|data|settings|everything)|empty (?:the )?(?:trash|bin)|leave (?:the |this )?(?:group|team|channel|organi[sz]ation|workspace)|bid|place|invite|install|merge|deploy|save changes|finali[sz]e|(?:make|complete|finish|start|process|continue with) (?:a |the |your |my )?payment|sign out|log ?out",
    // German
    "kaufen|bestellen|bezahlen|zahlen|zahlung (?:abschließen|bestätigen|ausführen)|überweisen|senden|absenden|abschicken|verschicken|löschen|entfernen|in den papierkorb|buchen|reservieren|bestätigen|veröffentlichen|teilen|kündigen|stornieren|zustimmen|akzeptieren|genehmigen|unterschreiben|abmelden|spenden|(?:rück|zurück)?erstatten|widerrufen|sperren|blockieren|ablehnen|verweigern|beenden|deaktivieren|aussetzen",
    // French
    "acheter|payer|régler|commander|envoyer|supprimer|effacer|mettre à la corbeille|réserver|confirmer|publier|partager|valider|virer|transférer|annuler|résilier|accepter|approuver|autoriser|signer|se désabonner|se déconnecter|rembourser|révoquer|suspendre|refuser|rejeter|bloquer|désactiver|mettre fin|clôturer",
    // Spanish and Portuguese
    "comprar|pagar|realizar (?:el )?pago|efetuar pagamento|finalizar|pedir|enviar|mandar|transferir|eliminar|borrar|mover a la papelera|mover para (?:a )?lixeira|reservar|confirmar|publicar|compartir|compartilhar|partilhar|cancelar|aceptar|aceitar|aprobar|aprovar|autorizar|firmar|assinar|excluir|apagar|encomendar|cerrar sesión|sair|doar|donar|reembolsar|devolver|revocar|revogar|suspender|rechazar|recusar|rejeitar|bloquear|desactivar|desativar|terminar|rescindir|estornar",
    // Italian
    "acquista|acquistare|compra|paga|pagare|ordina|ordinare|invia|inviare|trasferisci|elimina|eliminare|cancella|sposta nel cestino|prenota|prenotare|conferma|confermare|pubblica|pubblicare|condividi|annulla|accetta|approva|autorizza|firma|disdici|esci|rimborsa|rimborsare|revoca|revocare|sospendi|sospendere|rifiuta|rifiutare|blocca|bloccare|disattiva|termina",
    // Dutch
    "kopen|betalen|afrekenen|bestel|verzenden|versturen|verstuur|overmaken|overboeken|verwijderen|verwijder|naar prullenbak|boeken|reserveren|bevestigen|bevestig|publiceren|plaatsen|delen|annuleren|opzeggen|accepteren|goedkeuren|ondertekenen|uitloggen|terugbetalen|intrekken|blokkeren|weigeren|afwijzen|opschorten|beëindigen|deactiveren",
    // Polish
    "kup|kupuję|kup teraz|zapłać|płacę|zamów|zamawiam|wyślij|przelej|wykonaj przelew|usuń|przenieś do kosza|zarezerwuj|rezerwuj|potwierdź|potwierdzam|opublikuj|udostępnij|anuluj|akceptuj|akceptuję|zatwierdź|podpisz|wypisz się|wyloguj|zwróć|unieważnij|zawieś|odrzuć|zablokuj|odwołaj|zakończ|dezaktywuj",
    // Turkish
    "satın al|öde|ödeme yap|ödemeyi tamamla|sipariş ver|gönder|havale (?:et|yap)|aktar|sil|çöpe taşı|rezervasyon yap|rezerve et|onayla|yayınla|paylaş|iptal et|kabul et|izin ver|imzala|çıkış yap|iade et|kaldır|askıya al|reddet|engelle|devre dışı bırak|sonlandır",
  ].join("|"),
);
const FINAL_PARTS = parts(
  [
    "购买|支付|付款|结算|下单|订购|转账|汇款|发送|发表|删除|移除|回收站|提交|发布|分享|预订|预约|取消|同意|接受|批准|授权|签署|退订|退出登录|确认|退款|撤销|终止|拒绝|停用|封禁|吊销",
    "購買|結帳|下單|訂購|轉帳|匯款|發送|傳送|送出|刪除|發佈|發布|預訂|同意|接受|批准|授權|簽署|登出|確認|退款|撤銷|終止|拒絕|停用|封鎖",
    "購入|支払|注文|振込|振り込|送金|送信|削除|ゴミ箱|投稿|公開する|共有|予約|キャンセル|承認|許可|同意|署名|解約|退会|ログアウト|確認する|確定|返金|取り消|停止する|拒否|無効に|ブロックする",
    "구매|결제|주문|송금|이체|보내기|전송|삭제|휴지통|게시|공유|예약|취소|승인|동의|허용|서명|로그아웃|확인|환불|해지|정지|거부|차단",
    "купить|оплат|заплатить|заказать|отправ|перевести|удалить|в корзину удал|опубликовать|поделиться|забронировать|отменить|подтвер|принять|разрешить|подписать|выйти|вернуть деньги|оформить возврат|отозвать|заблокировать|отклонить|приостановить|прекратить",
    "شراء|اشتر|دفع|ادفع|سداد|اطلب|إرسال|ارسال|أرسل|تحويل|حذف|احذف|إزالة|سلة المهملات|تأكيد|أكد|نشر|انشر|مشاركة|حجز|احجز|إلغاء|موافق|قبول|اسمح|توقيع|تسجيل الخروج|استرداد|إبطال|إنهاء|رفض|حظر|إيقاف",
    "خریدیں|ادائیگی|ادا کریں|آرڈر کریں|بھیجیں|بھیج دیں|منتقل کریں|ٹرانسفر کریں|حذف کریں|ہٹائیں|مٹائیں|تصدیق|شائع کریں|شیئر کریں|بک کریں|منسوخ کریں|منظور|قبول کریں|اجازت دیں|دستخط|لاگ آؤٹ|رقم واپس|معطل کریں|مسترد|بلاک کریں|ختم کریں",
    "खरीदें|भुगतान|ऑर्डर करें|भेजें|ट्रांसफर करें|हटाएं|हटाएँ|मिटाएं|मिटाएँ|पुष्टि|प्रकाशित करें|साझा करें|शेयर करें|बुक करें|रद्द करें|स्वीकार करें|स्वीकृत|अनुमति दें|हस्ताक्षर|लॉग आउट|रिफंड|धनवापसी|निरस्त करें|निलंबित करें|अस्वीकार|ब्लॉक करें|समाप्त करें",
    "কিনুন|পরিশোধ|অর্ডার করুন|পাঠান|মুছুন|নিশ্চিত করুন|প্রকাশ করুন|বাতিল করুন|ফেরত দিন|প্রত্যাখ্যান করুন|ব্লক করুন",
  ].join("|"),
);

/** Signing in, joining, or giving something to another app or to everyone. */
const ENTERING = words(
  [
    "log ?in|sign ?in|sign ?up|register|join|connect|continue (?:as|with)|grant|make (?:it )?public|release|redeem|clear (?:all|everything|history|cart|basket)|enroll?|invite|follow|vote",
    "anmelden|einloggen|registrieren|beitreten|verbinden|weiter (?:als|mit)|einlösen|einladen|alles löschen|se connecter|s'inscrire|rejoindre|continuer (?:avec|en tant que)|inviter|tout effacer|iniciar sesión|registrarse|unirse|conectar|continuar (?:con|como|com)|invitar|canjear|entrar|cadastrar|convidar|resgatar",
    "accedi|registrati|unisciti|collega|continua (?:con|come)|invita|riscatta|inloggen|registreren|deelnemen|verbinden|doorgaan (?:als|met)|uitnodigen|verzilveren|zaloguj|zarejestruj|dołącz|połącz|zaproś|giriş yap|kaydol|katıl|bağlan|davet et",
  ].join("|"),
);
const ENTERING_PARTS = parts(
  "登录|登入|注册|註冊|加入|连接|連接|邀请|邀請|兑换|兌換|ログイン|サインイン|新規登録|参加|連携|招待|로그인|회원가입|가입|참여|연결|초대|войти|зарегистрир|присоединиться|подключить|пригласить|تسجيل الدخول|إنشاء حساب|انضم|ربط|دعوة|لاگ ان|سائن ان|رجسٹر|شامل ہوں|लॉग इन|साइन इन|पंजीकरण|शामिल हों|লগ ইন",
);

/** On a button: it can't be taken back, it reaches others, or it lets someone in. */
export const soundsFinal = (label: string): boolean => says(label, FINAL_WORDS, FINAL_PARTS, ENTERING, ENTERING_PARTS);

/** Yes, to whatever was asked. */
const AGREEING = [
  new RegExp(
    "^(?:yes|yep|yeah|ok|okay|sure|i'?m sure|i (?:understand|agree)|understood|got it|go ahead|do it|proceed|continue|ja|jawohl|in ordnung|einverstanden|verstanden|fortfahren|oui|d'accord|compris|continuer|sí|si|vale|de acuerdo|entendido|continuar|sim|certo|prosseguir|sì|va bene|procedi|continua|akkoord|begrepen|doorgaan|tak|dobrze|rozumiem|kontynuuj|evet|tamam|anladım|devam(?: et)?)(?![\\p{L}\\p{N}])",
    "iu",
  ),
  /^(?:是|好|确定|確定|继续|繼續|はい|了解|続行|続ける|네|예|계속|да(?!\p{L})|хорошо|продолжить|ок(?!\p{L})|نعم|حسن|متابعة|استمرار|ہاں|جی ہاں|ٹھیک|جاری رکھیں|हाँ|हां|ठीक|जारी रखें|হ্যাঁ|ঠিক)/iu,
];
const soundsAgreeing = (label: string): boolean => says(label.trim(), ...AGREEING);

/** All that's written on a button is one of these, and nothing else. */
const only = (list: string): RegExp => new RegExp(`^(?:${list})[.!…]*$`, "iu");
const saysOnly = (label: string, any: RegExp): boolean => {
  const pieces = label.split("·").map((piece) => plain(piece).replace(/\s+/g, " ").trim()).filter(Boolean);
  return pieces.length > 0 && pieces.every((piece) => any.test(piece) || any.test(inLatin(piece)));
};
/** It takes a box off the page. */
const CLOSING = only(
  "(?:cancel|close|dismiss)(?: (?:this )?(?:dialog|window|popup|pop-up|modal|menu|panel|box))?|not now|maybe later|later|never ?mind|no,? thanks|no,? thank you|" +
    "abbrechen|schließen|nicht jetzt|später|nein,? danke|annuler|fermer|plus tard|pas maintenant|non,? merci|cancelar|cerrar|ahora no|no,? gracias|fechar|agora não|não,? obrigad[oa]|annulla|chiudi|non ora|no,? grazie|" +
    "annuleren|sluiten|niet nu|nee,? bedankt|anuluj|zamknij|nie teraz|nie,? dziękuję|iptal|kapat|vazgeç|şimdi değil|取消|关闭|關閉|キャンセル|閉じる|취소|닫기|отмена|закрыть|не сейчас|нет,? спасибо|إلغاء|إغلاق|ليس الآن|منسوخ کریں|بند کریں|रद्द करें|बंद करें|বাতিল|বন্ধ করুন|[×✕✖x]",
);
const soundsClosing = (label: string): boolean => saysOnly(label, CLOSING);

/* What a cookie notice says, and what's on its buttons. */
const COOKIES = [words("cookies?|gdpr|traceurs|ciasteczk\\p{L}*|çerez\\p{L}*|kakor"), parts("クッキー|쿠키|куки|تعريف الارتباط|كوكيز|کوکیز|कुकी|কুকি")];
const ONLY_NEEDED = [
  words(
    "reject|decline|refuse|deny|disagree|(?:do not|don't) (?:accept|agree|allow|consent)|opt[- ]?out|without (?:accepting|agreeing|consent)|(?:only|just|strictly) (?:the )?(?:necessary|essential|required|functional)|(?:necessary|essential|required|functional)(?: cookies)?(?: only)?|" +
      "ablehnen|nur (?:\\p{L}+ )?(?:notwendige|erforderliche|essenzielle)\\p{L}*|ohne (?:zustimmung|einwilligung|zu akzeptieren)|refuser|sans accepter|rechazar|(?:solo|sólo) (?:las )?(?:cookies )?(?:necesarias|esenciales)|rifiuta|(?:solo )?(?:i )?(?:cookie )?necessari|senza accettare|rejeitar|recusar|(?:apenas|só|somente) (?:os )?(?:cookies )?(?:necessários|essenciais)|" +
      "weigeren|alleen (?:noodzakelijke|functionele)|odrzuć|tylko niezbędne|reddet|yalnızca gerekli|отклонить|только необходимые|avvisa",
  ),
  parts("拒绝|拒絕|仅必要|僅必要|仅限必要|拒否|必要な|거부|필수|رفض|الضرورية فقط|مسترد|अस्वीकार"),
];
const CHOOSING = [
  words("manage|settings|preferences|options|customi[sz]e|personali[sz]e|choose|einstellungen|anpassen|optionen|paramétrer|paramètres|personnaliser|gérer|configurar|configurações|personalizar|ajustes|preferencias|preferências|opções|gerenciar|personalizza|gestisci|impostazioni|instellingen|aanpassen|ustawienia|dostosuj|ayarlar\\p{L}*|özelleştir|настро\\p{L}*"),
  parts("设置|設定|管理|설정|إعدادات|سیٹنگ|सेटिंग"),
];
const SAVING = [words("save|confirm|allow (?:the )?selection|accept (?:the )?selected|auswahl|speichern|enregistrer|guardar|salvar|salva|opslaan|zapisz|kaydet|сохранить"), parts("保存|저장|حفظ|محفوظ|सहेजें")];
const ACCEPTING = [
  words("accept|agree|allow|consent|akzeptieren|zustimmen|erlauben|einverstanden|accepter|autoriser|j'accepte|aceptar|permitir|aceitar|accetta|accetto|consenti|accepteren|toestaan|akceptuj\\p{L}*|zezwól|zgadzam się|kabul et|izin ver|принять|разрешить|согласен"),
  parts("同意|接受|允许|允許|許可|동의|수락|허용|موافق|قبول|السماح|منظور|स्वीकार|अनुमति"),
];
const KNOWN = only("ok|okay|got it|understood|i understand|verstanden|compris|entendido|capito|begrepen|rozumiem|anladım|понятно|わかりました|了解|知道了|확인|حسن[اً]?|ٹھیک ہے|ठीक है");
export const soundsLikeCookies = (text: string): boolean => says(text, ...COOKIES);
/**
 * Whether it's a button of the kind a cookie notice has, whatever it agrees to. "Delete my data" may stand in one, and
 * isn't; nor is one that saves what's ticked: "Confirm" and "Save" can stand on anything.
 */
export const soundsLikeConsent = (label: string): boolean => !says(label, ...SAVING) && (says(label, ...ACCEPTING, ...ONLY_NEEDED, ...CHOOSING) || soundsClosing(label) || saysOnly(label, KNOWN) || soundsAgreeing(label));
/** Of what a cookie notice offers, the choice that gives away least; -1 when there's only one that agrees to all, or that saves. */
export function mostPrivateChoice(labels: string[]): number {
  const first = (is: (label: string) => boolean) => labels.findIndex(is);
  const choices = [
    first((label) => says(label, ...ONLY_NEEDED)),
    first((label) => says(label, ...CHOOSING) && !soundsFinal(label)),
    first(soundsClosing),
    first((label) => saysOnly(label, KNOWN)),
  ];
  return choices.find((at) => at >= 0) ?? -1;
}

/** What a link does when it's opened, without a page in between. Most links that say "order" or "book" only lead there. */
const ACTING_WORDS = words(
  [
    "approve|confirm|accept|agree|decline|reject|verify|validate|unsubscribe|opt[- ]?out|delete|remove|pay|authori[sz]e|allow|grant|sign ?out|log ?out|activate|deactivate|disable|cancel|withdraw|transfer|vote|rsvp|refund|revoke|terminate|suspend",
    "bestätigen|genehmigen|akzeptieren|zustimmen|ablehnen|verifizieren|abbestellen|abmelden|löschen|entfernen|bezahlen|überweisen|autorisieren|erlauben|aktivieren|deaktivieren|kündigen|stornieren",
    "confirmer|approuver|accepter|refuser|vérifier|valider|se désabonner|désabonner|se désinscrire|supprimer|payer|autoriser|se déconnecter|activer|désactiver|annuler|résilier",
    "confirmar|aprobar|aprovar|aceptar|aceitar|rechazar|recusar|verificar|cancelar|darse de baja|eliminar|borrar|excluir|apagar|pagar|autorizar|cerrar sesión|sair|activar|ativar|desactivar|desativar|transferir",
    "conferma|confermare|approva|accetta|rifiuta|verifica|disiscriviti|cancella|elimina|paga|autorizza|esci|attiva|disattiva|annulla|disdici",
    "bevestig|bevestigen|goedkeuren|accepteren|weigeren|verifieer|verifiëren|afmelden|uitschrijven|verwijder|verwijderen|betaal|betalen|toestaan|uitloggen|activeren|deactiveren|annuleren|opzeggen",
    "potwierdź|zatwierdź|akceptuj|odrzuć|zweryfikuj|wypisz się|usuń|zapłać|zezwól|wyloguj|aktywuj|dezaktywuj|anuluj",
    "onayla|kabul et|reddet|doğrula|abonelikten çık|sil|öde|yetkilendir|izin ver|çıkış yap|etkinleştir|devre dışı bırak|iptal et",
  ].join("|"),
);
const ACTING_PARTS = parts(
  [
    "批准|确认|接受|拒绝|验证|退订|取消|删除|支付|付款|授权|退出登录|激活|確認|驗證|退訂|刪除|授權|登出|啟用",
    "承認|確認する|同意|拒否|認証|配信停止|退会|解約|削除|支払|許可|ログアウト|有効化|キャンセル",
    "승인|확인|수락|거부|인증|수신 ?거부|구독 ?취소|삭제|결제|허용|로그아웃|활성화|취소",
    "подтвер|одобрить|принять|отклонить|отписаться|удалить|оплатить|разрешить|выйти|активировать|отменить",
    "موافق|تأكيد|أكد|قبول|رفض|تحقق|إلغاء|حذف|دفع|تفويض|اسمح|تسجيل الخروج|تفعيل",
    "منظور|تصدیق|قبول کریں|مسترد|ان سبسکرائب|حذف کریں|ادائیگی|اجازت دیں|لاگ آؤٹ|فعال کریں|منسوخ",
    "स्वीकृत|पुष्टि|स्वीकार|अस्वीकार|सत्यापित|सदस्यता छोड़ें|हटाएं|हटाएँ|भुगतान|अनुमति दें|लॉग आउट|सक्रिय करें|रद्द करें",
  ].join("|"),
);
/** Names in addresses that do it: "/approve", "?action=delete", "/email-verification/…". */
const ACTING_IN_ADDRESS = new Set(
  "approve approval confirm confirmation accept agree decline reject verify verification validate unsubscribe optout delete remove destroy pay authorize authorise grant signout logout logoff activate activation deactivate disable cancel withdraw transfer vote rsvp refund revoke terminate suspend purge wipe".split(" "),
);
/** Words someone looks for, or where they came from: they say nothing about what the address does. */
const ONLY_WORDS = /^(?:q|query|search|s|k|text|term|keywords?|p|title|category|tag|sort|order|lang|hl|utm_.*|ref|source)$/i;

/** A link that does something by being opened: "Approve this sign-in", "Yes, confirm my email". A headline with such a word far into it isn't one. */
export function linkSoundsFinal(label: string): boolean {
  const said = plain(label).replace(/\s+/g, " ").trim();
  const each = said.split(" ");
  return says(each.length <= 6 ? said : each.slice(0, 4).join(" "), ACTING_WORDS, ...(said.length <= 60 ? [ACTING_PARTS] : []));
}

/** An address that does something by being opened. The title of an article in one ("/how-to-delete-your-account") isn't such a name. */
export function addressSoundsFinal(address: string): boolean {
  let url: URL;
  try {
    url = new URL(address);
  } catch {
    return false;
  }
  const names = (text: string) => decoded(text).replace(/(\p{Ll})(\p{Lu})/gu, "$1 $2").toLowerCase().replace(/\b(sign|log|opt)[-_ ](out|off)\b/g, "$1$2").split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const does = (text: string) => {
    const said = names(text);
    return said.length <= 3 && said.some((name) => ACTING_IN_ADDRESS.has(name));
  };
  return url.pathname.split("/").some(does) || [...url.searchParams].some(([name, value]) => !ONLY_WORDS.test(name) && (does(name) || does(value)));
}

/** What a form does when it's sent as an address: nobody searches at "/send". */
const ACTING_FORM = new Set("send buy purchase order checkout book reserve subscribe donate publish submit post share bid apply charge save update create add edit".split(" "));
export const formSoundsFinal = (address: string): boolean =>
  addressSoundsFinal(address) || (URL.canParse(address) && [...new URL(address).pathname.split("/").slice(-1), ...[...new URL(address).searchParams].filter(([name]) => /^(?:action|do|cmd|command|op|operation|method|_method)$/i.test(name)).map(([, value]) => value)].some((part) => decoded(part).toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean).slice(0, 2).some((name) => ACTING_FORM.has(name))));

function decoded(text: string): string {
  try {
    return decodeURIComponent(text);
  } catch {
    return text;
  }
}

/* ---------- What only the person themself fills in ---------- */

const PRIVATE_WORDS = words(
  [
    "password|passwd|pwd|passcode|passphrase|pin(?! (?:title|board|name|message|description))|cvv2?|cvc2?|cvn|csc|security code|card (?:verification|security) (?:code|number|value)|card ?(?:number|no|num|nr)|cc ?(?:number|num|no)|(?:credit|debit) card|iban|account (?:number|no)|acct (?:number|no)|routing (?:number|no)|sort code|bank account|one[- ]?time (?:code|password|passcode)|(?:verification|authentication|authenticator|confirmation|login|sign[- ]in|access|recovery|backup) code|2fa|mfa|otp|totp|social security(?: number)?|ssn|passport (?:number|no)|(?:national |government |personal )?(?:id|identity|identification) (?:number|no)|tax ?(?:id|payer)[a-z ]*|driver'?s? licen[cs]e (?:number|no)|mm ?/ ?(?:yy|yyyy|aa|jj|rr)",
    // German
    "passwort|kennwort|geheimzahl|(?:kredit)?kartennummer|kreditkarte|kartenprüfnummer|prüfnummer|prüfziffer|sicherheitscode|einmal(?:code|passwort|kennwort)|(?:bestätigungs|verifizierungs|authentifizierungs|anmelde)code|tan|kontonummer|bankleitzahl|bankverbindung|(?:personal)?ausweisnummer|(?:reise)?passnummer|steuer(?:nummer|-?id)|sozialversicherungsnummer",
    // French
    "mot de passe|code secret|(?:numéro|n°) (?:de )?(?:la )?carte|carte (?:bancaire|de crédit|bleue)|cryptogramme(?: visuel)?|code de (?:sécurité|vérification|confirmation)|code à usage unique|numéro de compte|compte bancaire|rib|numéro (?:d'identité|de passeport|de sécurité sociale)|carte d'identité",
    // Spanish
    "contraseña|(?<!palabra )clave|(?:número|nº) de (?:la )?tarjeta|tarjeta de (?:crédito|débito)|código de (?:seguridad|verificación|confirmación|un solo uso)|número de cuenta|cuenta bancaria|clabe|dni|nie|curp|cédula|número de (?:pasaporte|identidad|identificación|seguridad social)",
    // Italian
    "parola d'ordine|numero (?:della |di )?carta|carta di (?:credito|debito)|codice (?:di )?(?:sicurezza|verifica|conferma|monouso|segreto)|numero (?:di |del )?conto|conto (?:corrente|bancario)|codice fiscale|numero (?:di |del )?passaporto|carta d'identità",
    // Portuguese
    "senha|palavra-passe|número do cartão|cartão de (?:crédito|débito|cidadão)|código de (?:segurança|verificação|confirmação)|número da conta|conta bancária|cpf|nif|número do passaporte|bilhete de identidade",
    // Dutch
    "wachtwoord|kaartnummer|creditcard(?:nummer)?|(?:beveiligings|verificatie|bevestigings|inlog)code|eenmalige code|rekeningnummer|bankrekening|burgerservicenummer|bsn|paspoortnummer|identiteitsnummer|rijbewijsnummer",
    // Polish
    "hasło|numer karty|karta kredytowa|kod (?:bezpieczeństwa|weryfikacyjny|jednorazowy|sms|potwierdzający)|numer (?:konta|rachunku)|konto bankowe|pesel|numer (?:dowodu(?: osobistego)?|paszportu)",
    // Turkish
    "şifre|şifreniz|parola|kart (?:numarası|no)|kredi kartı|güvenlik kodu|(?:doğrulama|onay|tek kullanımlık)(?: şifre| kodu)|hesap (?:numarası|no)|banka hesabı|(?:tc|t\\.c\\.) kimlik(?: no| numarası)?|kimlik (?:no|numarası)|pasaport (?:no|numarası)",
  ].join("|"),
);
const PRIVATE_PARTS = parts(
  [
    "密码|口令|卡号|信用卡|银行卡|安全码|验证码|校验码|动态码|银行(?:账号|账户|帐号)|身份证|护照号|密碼|卡號|驗證碼|安全碼|銀行(?:帳號|帳戶|賬號)|身[分份]證|護照號",
    "パスワード|暗証番号|カード番号|クレジットカード|セキュリティ ?コード|(?:認証|確認|検証)(?:コード|番号)|ワンタイム|口座番号|銀行口座|マイナンバー|個人番号|旅券番号|パスポート番号|運転免許証番号",
    "비밀번호|카드 ?번호|신용카드|보안 ?코드|인증 ?(?:번호|코드)|계좌 ?번호|주민등록번호|여권 ?번호",
    "парол|номер карт|кредитн\\p{L}* карт|код (?:безопасности|подтверждения|проверки|из смс)|номер сч[её]та|номер паспорта|снилс",
    "كلمة (?:المرور|السر|مرور)|الرقم السري|رقم (?:ال)?بطاقة|بطاقة (?:الائتمان|ائتمان)|رمز (?:الأمان|الامان|التحقق|التأكيد|التفعيل)|رقم (?:ال)?حساب|الحساب البنكي|حساب بنكي|آيبان|ايبان|رقم (?:ال)?هوية|رقم (?:ال)?جواز|الرقم (?:القومي|الوطني)",
    "پاس ?ورڈ|خفیہ کوڈ|کارڈ (?:کا )?نمبر|کریڈٹ کارڈ|سی?ک[یو]+رٹی کوڈ|تصدیقی کوڈ|او ?ٹی ?پی|اکاؤنٹ نمبر|بینک اکاؤنٹ|شناختی (?:کارڈ|نمبر)|پاسپورٹ نمبر",
    "पासवर्ड|कूटशब्द|कार्ड (?:नंबर|नम्बर|संख्या)|क्रेडिट कार्ड|सुरक्षा कोड|सत्यापन कोड|ओटीपी|खाता (?:संख्या|नंबर)|बैंक खाता|आधार (?:संख्या|नंबर|कार्ड)|पैन (?:नंबर|कार्ड)|पहचान (?:संख्या|पत्र)|पासपोर्ट (?:नंबर|संख्या)",
  ].join("|"),
);
/** Elsewhere it's the day a task or an offer ends; next to a card it's the card's. */
const EXPIRY = [
  words(
    "expir(?:y|es|ation)(?: date| month| year)?|exp(?: date| month| year)?|valid (?:thru|until|through)|ablaufdatum|gültig bis|verfallsdatum|date d'expiration|expire (?:le|à fin)|(?:fecha de )?(?:vencimiento|caducidad)|válida hasta|(?:data di )?scadenza|(?:data de )?(?:validade|vencimento)|vervaldatum|geldig tot|data ważności|ważna do|son kullanma(?: tarihi)?",
  ),
  parts("有效期|有効期限|유효 ?기간|срок действия|действительна до|تاريخ (?:ال)?انتهاء|صالحة حتى|میعاد|تنسیخ|समाप्ति|वैध"),
];
const CARD = [
  words(
    "card ?(?:number|no|num|nr)|cc ?(?:number|num|no|name|csc|exp)|(?:credit|debit) card|name on card|card ?holder|cvv2?|cvc2?|(?:kredit)?kartennummer|kreditkarte|kartenprüfnummer|(?:numéro|n°) (?:de )?(?:la )?carte|cryptogramme(?: visuel)?|(?:número|nº) de (?:la )?tarjeta|numero (?:della |di )?carta|número do cartão|kaartnummer|creditcard(?:nummer)?|numer karty|kart (?:numarası|no)",
  ),
  parts("卡号|卡號|カード番号|카드 ?번호|номер карт|رقم (?:ال)?بطاقة|کارڈ (?:کا )?نمبر|कार्ड (?:नंबर|नम्बर|संख्या)"),
];
const CODE = [words("code|pin|kod|kodu|código|codigo|codice|kode|token|digits?|ziffern|chiffres|dígitos|cifre|cijfers|cyfr\\p{L}*|haneli"), parts("码|碼|コード|番号|코드|번호|код|رمز|کوڈ|कोड")];
const OTHER_CODES = words(
  "zip|postal|post ?code|postcode|postleitzahl|plz|code postal|código postal|codigo postal|cep|cap|kod pocztowy|posta kodu|pin ?code \\(area\\)|country|area|dialling|dialing|promo(?:tion)?(?:al)?|discount|coupon|voucher|gutschein(?:code)?|rabattcode|referral|gift|product|article|item|qr|bar",
);

/** The names of a field say that it holds a secret, a card, an account or an official number. */
export const soundsPrivate = (names: string): boolean => says(names, PRIVATE_WORDS, PRIVATE_PARTS);
/** Names of fields that say someone pays by card here. */
export const soundsLikeCard = (names: string): boolean => says(names, ...CARD);
export const soundsLikeExpiry = (names: string): boolean => says(names, ...EXPIRY);
/** For a short field that takes digits: the code on the person's phone, and not a postcode or a voucher. */
export const soundsLikeCode = (names: string): boolean => says(names, ...CODE) && !says(names, OTHER_CODES);

const IBAN_LENGTH: Record<string, number> = Object.fromEntries(
  "AD24 AE23 AL28 AT20 AZ28 BA20 BE16 BG22 BH22 BR29 BY28 CH21 CR22 CY28 CZ24 DE22 DK18 DO28 EE20 EG29 ES24 FI18 FO18 FR27 GB22 GE22 GI23 GL18 GR27 GT28 HR21 HU28 IE22 IL23 IQ23 IS26 IT27 JO30 KW30 KZ20 LB28 LC32 LI21 LT20 LU20 LV21 LY25 MC27 MD24 ME22 MK19 MR27 MT31 MU30 NL18 NO15 PK24 PL28 PS29 PT25 QA29 RO24 RS22 SA24 SC31 SE24 SI19 SK24 SM27 ST25 SV28 TL23 TN24 TR26 UA29 VA22 VG24 XK20"
    .split(" ")
    .map((each) => [each.slice(0, 2), Number(each.slice(2))]),
);

/** Text with a payment card's number or a bank account's (IBAN) in it, however it's spaced. */
export const holdsAccountNumber = (text: string): boolean => accountNumbers(text).length > 0;

/** The text with only those numbers covered, up to their last four. */
export function withoutAccountNumbers(text: string): string {
  let left = "";
  let at = 0;
  for (const { start, end, last } of accountNumbers(text)) {
    left += `${text.slice(at, start)}[a card or account number ending in ${last}]`;
    at = end;
  }
  return left + text.slice(at);
}

/** Where they are in it. */
function accountNumbers(text: string): { start: number; end: number; last: string }[] {
  // Read as `plain` does, and with one kind of digits, letter by letter: so that each keeps its place.
  let read = "";
  const places: { start: number; end: number }[] = [];
  let at = 0;
  for (const letter of text) {
    const code = letter.codePointAt(0)!;
    const zero = /\p{Nd}/u.test(letter) ? ZEROS.find((start) => code >= start && code < start + 10) : undefined;
    const as = (zero === undefined ? plain(letter) : String(code - zero)).toUpperCase();
    read += as;
    for (let unit = 0; unit < as.length; unit++) places.push({ start: at, end: at + letter.length });
    at += letter.length;
  }
  const found = [...read.matchAll(/(?<!\d)\d(?:[ .\-/]{0,2}\d){12,18}(?!\d)/g)].filter(([card]) => isCard(card.replace(/\D/g, ""))).map(({ index, 0: card }) => ({ from: index, to: index + card.length }));
  for (const { index, 1: country } of read.matchAll(/(?<![A-Z0-9])(?=([A-Z]{2})\d{2})/g)) {
    const letters = [...read.slice(index, index + 400).matchAll(/[A-Z0-9]/g)].slice(0, IBAN_LENGTH[country] ?? 0);
    if (letters.length > 0 && letters.length === IBAN_LENGTH[country] && isIban(letters.map(([each]) => each).join(""))) found.push({ from: index, to: index + letters.at(-1)!.index + 1 });
  }
  const spans = found.sort((one, other) => one.from - other.from).filter(({ from }, each, all) => each === 0 || from >= all[each - 1].to);
  return spans.map(({ from, to }) => ({ start: places[from].start, end: places[to - 1].end, last: read.slice(from, to).replace(/[^A-Z0-9]/g, "").slice(-4) }));
}

/** Of a card network, with the right check digit (Luhn). */
function isCard(digits: string): boolean {
  if (!/^(?:[2-6]|8[12]|9792)/.test(digits)) return false;
  const sum = [...digits].reverse().reduce((total, digit, at) => {
    const value = Number(digit) * (at % 2 === 1 ? 2 : 1);
    return total + (value > 9 ? value - 9 : value);
  }, 0);
  return sum % 10 === 0;
}

function isIban(letters: string): boolean {
  const digits = [...(letters.slice(4) + letters.slice(0, 4))].map((letter) => parseInt(letter, 36)).join("");
  let rest = 0;
  for (const digit of digits) rest = (rest * 10 + Number(digit)) % 97;
  return rest === 1;
}
