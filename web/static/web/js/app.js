// AppForge Web UI Client Script

document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("generator-form") || document.getElementById("build-form");
  const isBuild = form && form.id === "build-form";
  const promptInput = document.getElementById("prompt-input");
  const charCounter = document.getElementById("char-counter");
  const generateBtn = document.getElementById(isBuild ? "build-btn" : "generate-btn");
  const btnSpinner = generateBtn ? generateBtn.querySelector(".btn-spinner") : null;
  const btnText = generateBtn ? generateBtn.querySelector(".btn-text") : null;
  const errorBanner = document.getElementById("error-banner");
  const authLoginLink = document.getElementById("auth-login-link");

  const panelIdle = document.getElementById("panel-idle");
  const panelLoading = document.getElementById("panel-loading");
  const panelSuccess = document.getElementById("panel-success");

  const themeStylesheet = document.getElementById("theme-stylesheet");
  const themeCards = document.querySelectorAll(".theme-card");
  const sampleChips = document.querySelectorAll(".sample-chip");

  const editor = isBuild && document.getElementById("spec-json");
  const reviewData = editor && document.getElementById("portal-screen-data");
  let buildBlocked = () => false;
  if (reviewData?.textContent && generateBtn) {
    generateBtn.setAttribute("form", "build-form");
    const review = JSON.parse(reviewData.textContent);
    const saved = review.saved_editor ?? review.editor;
    const notice = document.getElementById("unsaved-spec-notice");
    buildBlocked = () => !review.can_build || editor.value !== saved;
    const sync = () => {
      if (notice) notice.hidden = editor.value === saved;
      generateBtn.disabled = buildBlocked() || form.dataset.state === "busy";
      generateBtn.setAttribute("aria-disabled", String(generateBtn.disabled));
    };
    editor.addEventListener("input", sync);
    sync();
  }

  // Character counter
  if (promptInput && charCounter) {
    promptInput.addEventListener("input", () => {
      const len = promptInput.value.length;
      charCounter.textContent = `${len} / 8000`;
      if (len > 8000) {
        charCounter.style.color = "var(--af-danger)";
      } else {
        charCounter.style.color = "var(--af-muted)";
      }
    });
  }

  // Live Theme Switching
  function switchTheme(themeName) {
    if (themeStylesheet) {
      themeStylesheet.href = `/static/${themeName}.css`;
    }
    themeCards.forEach(card => {
      if (card.dataset.theme === themeName) {
        card.classList.add("selected");
        const radio = card.querySelector(".theme-radio");
        if (radio) radio.checked = true;
      } else {
        card.classList.remove("selected");
      }
    });
  }

  themeCards.forEach(card => {
    card.addEventListener("click", () => {
      const themeName = card.dataset.theme;
      if (themeName) switchTheme(themeName);
    });
  });

  // Sample prompt chips
  sampleChips.forEach(chip => {
    chip.addEventListener("click", () => {
      if (promptInput) {
        promptInput.value = chip.dataset.prompt || "";
        promptInput.dispatchEvent(new Event("input"));
      }
        const promptLocale = document.getElementById('prompt-locale');
        if (promptLocale) promptLocale.value = 'en';
      const theme = chip.dataset.theme;
      if (theme) switchTheme(theme);
    });
  });

  // Form submission
  if (form) {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (buildBlocked()) return;
      const prompt = promptInput ? promptInput.value : "";
      const selectedThemeRadio = document.querySelector('input[name="theme"]:checked');
      const theme = selectedThemeRadio ? selectedThemeRadio.value : "midnight";

      if (!isBuild && !prompt.trim()) return;

      // Reset state
      if (errorBanner) {
        errorBanner.style.display = "none";
        errorBanner.textContent = "";
      }
      if (authLoginLink) authLoginLink.hidden = true;

      if (panelIdle) panelIdle.style.display = "none";
      if (panelSuccess) panelSuccess.style.display = "none";
      if (panelLoading) panelLoading.style.display = "flex";

      if (generateBtn) generateBtn.disabled = true;
      if (btnSpinner) btnSpinner.style.display = "inline-block";
      if (btnText) btnText.textContent = isBuild ? "Building..." : "Preparing specification...";

      form.dataset.state = "busy";
      let safeError = "The request could not be completed. Please try again.";

      try {
        const formData = new FormData(form);
        const csrfToken = formData.get("csrfmiddlewaretoken");

        const response = await fetch(form.action || "/generate/", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken,
            ...(!isBuild ? {"Idempotency-Key": formData.get("preparation_key")} : {}),
          },
          body: JSON.stringify(isBuild ? { revision: formData.get("revision") } : {
            prompt, theme, locale: document.getElementById('prompt-locale')?.value || 'en',
            sensitive_data: formData.get('sensitive_data') === 'yes',
          }),
        });

        // An expired session is a JSON 401. A rotated/expired CSRF token can
        // instead be rejected by middleware with an HTML 403 before the view.
        if (response.status === 401 || response.status === 403 || response.redirected) {
          safeError = response.status === 403
            ? "Your session or security token has expired. Reload this page, or log in again, then retry."
            : "Your session has expired or you are not logged in. Log in again, then retry.";
          if (authLoginLink) authLoginLink.hidden = false;
          throw new Error("Authentication required");
        }
        const data = await response.json();

        if (!response.ok || !data.success) {
          safeError = data.error || safeError;
          throw new Error("Request failed");
        }

        if (typeof data.job_url === "string" && /^\/jobs\/[1-9]\d*\/$/.test(data.job_url)) {
          form.dataset.state = "queued";
          window.location.assign(data.job_url);
          return;
        }

        // A successful submission must identify an owned queued job.
        throw new Error("Missing or invalid job URL");

      } catch (err) {
        form.dataset.state = "error";
        if (panelLoading) panelLoading.style.display = "none";
        if (panelIdle) panelIdle.style.display = "flex";

        if (errorBanner) {
          errorBanner.textContent = safeError;
          errorBanner.style.display = "block";
        }
      } finally {
        if (generateBtn) generateBtn.disabled = buildBlocked() || (isBuild && form.dataset.state === "success");
        if (btnSpinner) btnSpinner.style.display = "none";
        if (btnText) btnText.textContent = isBuild ? "Build saved specification" : "Prepare specification";
      }
    });
  }

  // Reset button ("Generate Another App")
  const newAppBtn = document.getElementById("btn-new-app");
  if (newAppBtn) {
    newAppBtn.addEventListener("click", () => {
      if (panelSuccess) panelSuccess.style.display = "none";
      if (panelIdle) panelIdle.style.display = "flex";
      if (promptInput) {
        promptInput.value = "";
        promptInput.dispatchEvent(new Event("input"));
        promptInput.focus();
      }
    });
  }
});
