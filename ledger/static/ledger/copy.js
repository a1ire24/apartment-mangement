document.querySelectorAll(".copy").forEach(button => {
  button.addEventListener("click", async () => {
    const notice = document.querySelector("#notice");
    button.disabled = true;
    try {
      const response = await fetch(button.dataset.url, {cache: "no-store"});
      if (!response.ok) throw new Error();
      const {text} = await response.json();
      try {
        await navigator.clipboard.writeText(text);
        notice.textContent = "خلاصه‌حساب کپی شد.";
      } catch {
        const dialog = document.querySelector("dialog");
        const area = dialog.querySelector("textarea");
        area.value = text;
        dialog.showModal();
        area.select();
      }
    } catch {
      notice.textContent = "دریافت خلاصه‌حساب انجام نشد. صفحه را تازه‌سازی کنید.";
    } finally {
      button.disabled = false;
    }
  });
});
