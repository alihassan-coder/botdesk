"""Words that mean something only in the chat they were written in never become a routine (ADR 0065): it would send a
draft nobody saw, or do "the second one" of a list that isn't there."""

import pytest

from src.runtime.same_request import gives_something_away, stands_alone

ANSWERS = [
    "Looks good, send the newsletter to all customers",
    "Yes, send the newsletter to all customers",
    "yes send the newsletter to all customers",
    "Hi Nova, yes, send the newsletter to all customers",
    "Ok, post the weekly report in marketing",
    "okay post the weekly report in marketing",
    "Do it and tell the whole team",
    "Go on and tell the whole team",
    "Go ahead and post the weekly report",
    "Perfect, post the weekly report in marketing",
    "Thanks, now post the weekly report in marketing",
    "No, post the weekly report in marketing",
    "Then post the weekly report in marketing",
    "\U0001f44d post the weekly report in marketing",
    "2, and post the weekly report in marketing",
    "Works for me, post the weekly report in marketing",
    "Sounds like a plan, book a meeting room",
    "yea post the weekly report in marketing",
    "Let's go, post the weekly report in marketing",
    "Use the blue picture for LinkedIn today",
    "Try again with the new numbers",
    # German
    "Los geht's, schick alles an alle Kunden",
    "Freigabe erteilt, an alle Kunden schicken",
    "Nimm die zweite Variante für alle Kunden",
    "Ja, schick den Newsletter an alle Kunden",
    "Passt, schick den Newsletter an alle Kunden",
    "Sieht gut aus, schick den Newsletter an alle Kunden",
    "Mach weiter und schick den Newsletter an alle Kunden",
    "Alles klar, schick den Newsletter an alle Kunden",
    # Spanish
    "Sí, manda el boletín a todos los clientes",
    "Vale, manda el boletín a todos los clientes",
    "Está bien, manda el boletín a todos los clientes",
    "Hazlo y avisa a todo el equipo",
    "Me parece bien, manda el boletín a clientes",
    "Usa la segunda opción para los clientes",
    "Adelante, manda el boletín a todos los clientes",
    # French
    "Oui, envoie la newsletter à tous les clients",
    "D'accord, envoie la newsletter à tous les clients",
    "C'est bon, envoie la newsletter à tous les clients",
    "Vas-y, envoie la newsletter à tous les clients",
    "Parfait, envoie la newsletter à tous les clients",
    # Roman Urdu
    "Haan, newsletter sab customers ko bhej do",
    "Theek hai, newsletter sab customers ko bhej do",
    "ji bilkul newsletter sab customers ko bhej do",
    "Acha newsletter sab customers ko bhej do",
    "kar do aur team ko bata do",
    "bhej dain sab customers ko abhi",
    "sab ko bhej do abhi ke abhi",
    # Urdu
    "ہاں، نیوز لیٹر سب گاہکوں کو بھیج دیں",
    "ٹھیک ہے، نیوز لیٹر سب گاہکوں کو بھیج دیں",
    "جی بالکل، نیوز لیٹر سب گاہکوں کو بھیج دیں",
]

POINTS = [
    "do the second one for the team",
    "Send it to all customers now",
    "Summarise my emails and send it to me",
    "Read my new emails and answer them",
    "Post that in the marketing channel",
    "Post this in the marketing channel",
    "Tell the team what's in these files",
    "Send her the new numbers today",
    "Ask them for the open invoices",
    "Take the first and tell the team",
    "Send the first to all customers",
    "Send the others to all customers",
    "Send option B to all customers",
    "Send the draft to all customers",
    "Send your draft to all customers",
    "Send what you wrote to all customers",
    "Send the summary to all customers",
    "Send the report as is to finance",
    "Make the text a bit friendlier for Sara",
    "Publish the post on LinkedIn today",
    "Forward to Sara and archive afterwards",
    "Write two more posts for LinkedIn",
    "Write another post for our LinkedIn",
    "Put the list above into the sheet",
    "Look there for the open invoices",
    "It's Monday: list the open invoices",
    # German
    "Schick es an alle Kunden raus",
    "Schick das an alle Kunden raus",
    "Schick die an alle Kunden raus",
    "Mach das fertig und sag Bescheid",
    "Schick ihnen die offenen Rechnungen",
    "Schick diese Mail an alle Kunden",
    "Schick die Mail an alle Kunden",
    "Nimm den zweiten und sag Bescheid",
    "Schick den Entwurf an alle Kunden",
    "Fasse die Mails zusammen und schick sie mir",
    "Sag dem Team was davon wichtig ist",
    # Spanish
    "Envíalo a todos los clientes hoy",
    "Envialo a todos los clientes hoy",
    "Puedes enviarlo a todos los clientes hoy",
    "Manda eso a todos los clientes",
    "Manda este correo a todos los clientes",
    "Manda el segundo a todos los clientes",
    "Manda el correo a todos los clientes",
    "Resume los correos y mándamelos aquí",
    "Resume los de ayer para el equipo",
    # French
    "Envoie-le à tous les clients maintenant",
    "Envoie le à tous les clients maintenant",
    "Envoie ça à tous les clients maintenant",
    "Envoie ce mail à tous les clients",
    "Envoie le deuxième à tous les clients",
    "Envoie le mail à tous les clients",
    "Tu peux l'envoyer à tous les clients",
    "Envoie celui de lundi aux clients",
    # Roman Urdu
    "isko sab customers ko bhej do",
    "is ko sab customers ko bhej do",
    "is email ka jawab bhej do",
    "ye sab customers ko bhej do",
    "dusra wala sab customers ko bhej do",
    "un ko naya invoice bhej do",
    "usi email ka jawab bhej do",
    # Urdu
    "اسے سب گاہکوں کو بھیج دیں",
    "یہ سب گاہکوں کو بھیج دیں",
    "دوسری والی سب گاہکوں کو بھیج دیں",
    "اِس ای میل کا جواب بھیج دیں",
    # Japanese
    "それをお客様全員に送ってください",
    "はい、ニュースレターをお客様全員に送って",
]

SAYS_IT_ALL = [
    "Summarise yesterday's new emails",
    "Good morning! What's on my calendar this week",
    "List the deals above 100 dollars",
    "Are there any new leads in HubSpot",
    "Go through my inbox and list the bills",
    "What did our customers write last week",
    "Prepare me for the first meeting of the day",
    "Send me the last 5 invoices",
    "Send the weekly report to finance",
    "Send our newsletter to all customers",
    "Remind the customers with open invoices",
    "Is the shop up? We promised 24/7",
    "Fasse die neuen Mails von gestern zusammen",
    "Fasse das neue Postfach zusammen bitte",
    "Was steht diese Woche in meinem Kalender",
    "Zeig mir das Wetter in Karachi",
    "Zeig mir die erste Rechnung von heute",
    "Können Sie die neuen Mails zusammenfassen",
    "Resume los correos nuevos de ayer",
    "Resume los artículos nuevos de ayer",
    "Qué hay esta semana en mi calendario",
    "Resume lo que llegó ayer de clientes",
    "Résume les nouveaux mails d'hier soir",
    "Qu'est-ce que j'ai cette semaine au calendrier",
    "Est-ce qu'il y a de nouvelles factures",
    "kal ki nayi emails ka khulasa",
    "is hafte ki meetings ki list banao",
    "کل کی نئی ای میلز کا خلاصہ بنائیں",
    "اس ہفتے کی نئی ای میلز کا خلاصہ بنائیں",
    "昨日の新しいメールを要約して",
]


@pytest.mark.parametrize("text", ANSWERS)
def test_an_answer_is_no_request_of_its_own(text: str) -> None:
    assert not stands_alone(text, called=("Nova", "nova"))


@pytest.mark.parametrize("text", POINTS)
def test_what_points_at_something_in_the_chat_does_not_stand_alone(text: str) -> None:
    assert not stands_alone(text)


@pytest.mark.parametrize("text", SAYS_IT_ALL)
def test_what_says_it_all_stands_alone(text: str) -> None:
    assert stands_alone(text)


@pytest.mark.parametrize(
    "text",
    [
        "Hi Nova, please send our newsletter to all customers",
        "Post the weekly report in marketing",
        "Check the shop and reply to new reviews",
        "Pay the invoices that are due today",
        "Schicke den Kunden unseren Newsletter",
        "Leite neue Rechnungen an die Buchhaltung weiter",
        "Envía nuestro boletín a todos los clientes",
        "Publie notre newsletter sur LinkedIn",
        "sab customers ko newsletter bhej do",
        "سب گاہکوں کو نیوز لیٹر بھیج دیں",
    ],
)
def test_what_goes_out_or_cant_be_taken_back(text: str) -> None:
    assert gives_something_away(text, called=("Nova", "nova"))


@pytest.mark.parametrize(
    "text", ["Summarise yesterday's new emails", "Prüfe die offenen Rechnungen", "List the posts we made"]
)
def test_what_only_looks(text: str) -> None:
    assert not gives_something_away(text)
