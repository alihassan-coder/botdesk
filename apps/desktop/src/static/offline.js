// Shows which server couldn't be reached (the app passes it as ?server=…). Text only, never HTML.
const server = new URLSearchParams(location.search).get("server");
if (server) document.getElementById("server").textContent = server;
