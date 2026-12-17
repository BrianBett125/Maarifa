(() => {
  const update = (form) => {
    const minutes = form.querySelector('[data-schedule-minutes]');
    const deadline = form.querySelector('[data-schedule-deadline]');
    const days = [...form.querySelectorAll('input[name="days"]')];
    const hint = form.querySelector('#schedule-capacity-hint');
    const startValue = deadline.dataset.scheduleToday;
    const start = startValue ? new Date(`${startValue}T00:00:00Z`) : null;
    const end = deadline.value ? new Date(`${deadline.value}T00:00:00Z`) : null;
    const weekdays = new Set(days.filter((input) => input.checked).map((input) => Number(input.value)));
    let count = 0;
    if (start && end && end >= start) {
      for (const day = new Date(start); day <= end; day.setUTCDate(day.getUTCDate() + 1)) {
        if (weekdays.has((day.getUTCDay() + 6) % 7)) count += 1;
      }
    }
    const capacity = count * (Number(minutes.value) || 0);
    hint.textContent = `${count} available study days · ${capacity.toLocaleString()} minutes of capacity through the selected deadline.`;
  };
  document.querySelectorAll('.schedule-generate-form').forEach(update);
  for (const eventName of ['change', 'input']) {
    document.addEventListener(eventName, (event) => {
      const form = event.target.closest?.('.schedule-generate-form');
      if (form) update(form);
    });
  }
})();
