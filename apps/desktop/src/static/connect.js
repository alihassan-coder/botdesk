// The connect screen's only script. It talks to the app through window.botdeskConnect
// (connect-preload.ts); the app checks the address and opens it.
const form = document.getElementById("connect");
const input = document.getElementById("address");
const message = document.getElementById("message");
const submit = document.getElementById("submit");
const cancel = document.getElementById("cancel");

function say(text, kind) {
  message.textContent = text;
  if (kind) message.dataset.kind = kind;
  else delete message.dataset.kind;
  input.setAttribute("aria-invalid", kind === "error" ? "true" : "false");
}

async function init() {
  const start = await window.botdeskConnect.start();
  if (!start) return;
  input.value = start.address;
  cancel.hidden = !start.changing;
  input.focus();
  input.select();
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (submit.disabled) return;
  submit.disabled = true;
  form.setAttribute("aria-busy", "true");
  submit.textContent = "Checking…";
  say("Checking that this address is a BotDesk server…");
  try {
    const result = await window.botdeskConnect.connect(input.value);
    if (result.ok) say("Connected. Opening BotDesk…", "ok");
    else say(result.error || "Couldn't connect.", "error");
  } catch {
    say("Couldn't connect. Try again.", "error");
  } finally {
    submit.disabled = false;
    form.removeAttribute("aria-busy");
    submit.textContent = "Connect";
  }
});

input.addEventListener("input", () => {
  if (message.dataset.kind === "error") say("");
});

cancel.addEventListener("click", () => window.botdeskConnect.cancel());
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !cancel.hidden) window.botdeskConnect.cancel();
});

init();
