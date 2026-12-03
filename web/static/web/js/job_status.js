// Poll only this owner's job; failures stop after a bounded number of retries.
document.addEventListener("DOMContentLoaded", () => {
  const section = document.querySelector("[data-status-url]");
  if (!section) return;
  const output = document.getElementById("job-status");
  const message = document.getElementById("job-message");
  const next = document.getElementById("job-next");
  const indicator = section.querySelector(".job-status-indicator");
  let delay = 1000;
  let failures = 0;
  const poll = async () => {
    try {
      const response = await fetch(section.dataset.statusUrl, {credentials: "same-origin", cache: "no-store"});
      if (response.status === 401 || response.status === 403 || response.redirected) {
        section.dataset.connection = "expired";
        message.textContent = "Your session expired. Log in and return to history.";
        next.href = "/accounts/login/?next=/history/";
        next.textContent = "Log in";
        return;
      }
      if (response.status === 404) {
        section.dataset.connection = "unavailable";
        message.textContent = "This work is unavailable. Return to history.";
        return;
      }
      if (!response.ok) throw new Error("status unavailable");
      const data = await response.json();
      if (!["queued", "running", "succeeded", "failed", "interrupted"].includes(data.status)) throw new Error("invalid status");
      failures = 0;
      section.dataset.connection = "connected";
      section.dataset.jobState = data.status;
      message.textContent = data.message || "";
      output.textContent = data.status.charAt(0).toUpperCase() + data.status.slice(1);
      if (indicator) indicator.dataset.state = data.status;
      if (data.status === "succeeded") {
        if (typeof data.next_url === "string" && /^\/(drafts|builds)\/[1-9]\d*\/$/.test(data.next_url)) {
          next.href = data.next_url;
          next.textContent = data.operation === "prepare" ? "Review specification" : "View build result";
        }
        return;
      }
      if (data.status === "failed" || data.status === "interrupted") return;
      delay = Math.min(delay * 2, 10000);
      setTimeout(poll, delay);
    } catch (_) {
      failures += 1;
      section.dataset.connection = "reconnecting";
      message.textContent = "Connection lost. Reconnecting...";
      if (failures >= 4) {
        section.dataset.connection = "unavailable";
        message.textContent = "Status is temporarily unavailable. Reload this page or return to history.";
        return;
      }
      delay = Math.min(delay * 2, 10000);
      setTimeout(poll, delay);
    } finally {
      section.dataset.initialPending = "false";
    }
  };
  poll();
});
