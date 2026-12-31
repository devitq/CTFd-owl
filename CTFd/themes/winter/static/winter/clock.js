(() => {
  const clock = document.querySelector("#clock");
  if (clock) {
    const { start, end } = window.init;
    const digits = clock.querySelectorAll("span");
    const plurals = new Intl.PluralRules("ru");
    const units = [
      {one: "день", few: "дня", many: "дней"},
      {one: "час", few: "часа", many: "часов"},
      {one: "минута", few: "минуты", many: "минут"},
      {one: "секунда", few: "секунды", many: "секунд"},
    ];
    function tick() {
      const now = Math.floor(Date.now() / 1000);
      const target = start > now ? start : end;
      clock.hidden = !(target > now);
      if (clock.hidden) return;
      clock.querySelector("p").textContent = start > now ? clock.dataset.start : clock.dataset.end;
      const t = target - now;
      [t / 86400, t / 3600 % 24, t / 60 % 60, t % 60].forEach((value, i) => {
        const count = Math.floor(value);
        digits[i].textContent = String(count).padStart(2, "0");
        digits[i].nextSibling.textContent = units[i][plurals.select(count)];
      });
      setTimeout(tick, 1000);
    }
    tick();
  }
})();
