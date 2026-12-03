document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("sql-form");
  if (!form) return;
  const output = document.getElementById("sql-terminal-output");
  const confirmation = document.getElementById("sql-confirmation");
  let token = null;
  let busy = false;

  function appendLine(text, cls) {
    const line = document.createElement("pre");
    line.className = "term-line" + (cls ? " " + cls : "");
    line.textContent = text;
    output.appendChild(line);
    output.scrollTop = output.scrollHeight;
  }

  async function send(payload) {
    if (busy) return;
    busy = true;
    try {
      const response = await fetch(form.action, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": new FormData(form).get("csrfmiddlewaretoken"),
        },
        body: JSON.stringify(payload),
      });
      if (response.status === 401 || response.status === 403) {
        token = null;
        confirmation.hidden = true;
        appendLine("Your session expired or permission was denied. Log in again or contact an administrator.", "error-msg");
        return;
      }
      const data = await response.json();
      token = data.confirmation_required ? data.token : null;
      confirmation.hidden = !token;
      if (data.sql) appendLine(data.sql, "system-msg");
      if (data.error) appendLine(data.error, "error-msg");
      if (data.message) appendLine(data.message, "info-msg");
      if (data.result) appendLine(JSON.stringify(data.result, null, 2));
    } catch (_) {
      token = null;
      confirmation.hidden = true;
      appendLine("The request could not be completed. Please try again.", "error-msg");
    } finally {
      busy = false;
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const input = document.getElementById("sql-input");
    const query = input.value.trim();
    if (!query) return;
    appendLine("sql> " + query, "system-msg");
    send({ action: "query", query });
    input.value = "";
  });

  document.getElementById("sql-confirm").addEventListener("click", () => {
    if (token) send({ action: "confirm", token });
  });
  document.getElementById("sql-cancel").addEventListener("click", () => send({ action: "cancel" }));
});
