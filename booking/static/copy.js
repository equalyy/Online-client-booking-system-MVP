const copyButton = document.querySelector("[data-copy]");

if (copyButton) {
  copyButton.addEventListener("click", async () => {
    const field = document.getElementById(copyButton.dataset.copy);
    const message = document.getElementById("copy-message");
    try {
      await navigator.clipboard.writeText(field.value);
      message.textContent = "Ссылка скопирована.";
    } catch {
      field.focus();
      field.select();
      message.textContent = "Ссылка выделена. Скопируйте её вручную.";
    }
  });
}
