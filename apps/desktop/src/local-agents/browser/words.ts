/*
 * What the words on a page say about a button (ADR 0058): whether it can't be taken back, or reaches others. In the
 * languages people use most. Pure.
 */

/** Words on buttons that can't be taken back or reach others, in the languages people use most. */
const FINAL_WORDS =
  /(?<!\p{L})(?:pay|buy|order|purchase|check ?out|subscribe|book|reserve|send|submit|post|publish|share|tweet|reply|comment|delete|remove|erase|cancel|close account|deactivate|transfer|withdraw|deposit|confirm|sign|accept|agree|approve|authori[sz]e|allow|apply|donate|bid|place|invite|install|merge|deploy|save changes|kaufen|bestellen|bezahlen|senden|absenden|löschen|buchen|bestätigen|veröffentlichen|comprar|pagar|enviar|eliminar|borrar|reservar|confirmar|publicar|excluir|apagar|acheter|payer|commander|envoyer|supprimer|réserver|confirmer|publier|valider|acquista|paga|ordina|invia|elimina|prenota|conferma|pubblica|satın al|öde|gönder|sil|onayla|yayınla|kopen|betalen|verzenden|verwijderen)(?!\p{L})/iu;
const FINAL_PARTS =
  /购买|支付|付款|下单|发送|删除|提交|发布|确认|購入|支払|注文|送信|削除|投稿|予約|確認|구매|결제|주문|보내기|삭제|게시|확인|купить|оплатить|заказать|отправить|удалить|опубликовать|подтвердить|شراء|دفع|ادفع|إرسال|ارسال|حذف|تأكيد|نشر|بھیجیں|خریدیں|ادائیگی|تصدیق|भेजें|खरीदें|भुगतान|हटाएं|पुष्टि|কিনুন|পাঠান|মুছুন/iu;

export const soundsFinal = (label: string): boolean => FINAL_WORDS.test(label) || FINAL_PARTS.test(label);
