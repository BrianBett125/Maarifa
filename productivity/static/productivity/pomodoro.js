(() => {
    const roots = [...document.querySelectorAll('[data-pomodoro-root]')];
    if (!roots.length) return;
    const timers = new WeakMap();
    const promptNode = document.querySelector('#pomodoro-break');
    let completionRequested = false;

    function startClock(root) {
        clearInterval(timers.get(root));
        const node = root.querySelector('[data-ends]');
        if (!node) return;
        const end = Date.parse(node.dataset.ends);
        const out = root.querySelector('[data-countdown]');
        const tick = () => {
            const left = Math.max(0, Math.floor((end - Date.now()) / 1000));
            if (out) {
                out.textContent = `${String(Math.floor(left / 60)).padStart(2, '0')}:${String(left % 60).padStart(2, '0')}`;
            }
            if (left === 0 && !completionRequested) {
                completionRequested = true;
                clearInterval(timers.get(root));
                const form = root.querySelector('[data-pomodoro-stop]');
                if (form && !document.hidden) {
                    const finish = form.querySelector('[name="completed"][value="true"]');
                    form.requestSubmit(finish || undefined);
                    if (window.Notification && Notification.permission === 'granted' && promptNode) {
                        new Notification(JSON.parse(promptNode.textContent));
                    }
                }
            }
        };
        tick();
        timers.set(root, setInterval(tick, 1000));
    }

    const startAll = () => {
        completionRequested = false;
        roots.forEach(startClock);
    };
    document.body.addEventListener('htmx:afterSwap', startAll);
    document.body.addEventListener('pomodoro-state-changed', (event) => {
        roots.forEach((root) => {
            if (event.target && (root === event.target || root.contains(event.target))) return;
            const url = `/pomodoro/?target_id=${encodeURIComponent(root.id)}`;
            window.htmx?.ajax('GET', url, {target: root, swap: 'innerHTML'});
        });
    });
    document.addEventListener('visibilitychange', () => {
        if (document.hidden) roots.forEach((root) => clearInterval(timers.get(root)));
        else startAll();
    });
    document.addEventListener('click', async (event) => {
        if (!event.target.closest('[data-notify]')) return;
        const root = event.target.closest('[data-pomodoro-root]');
        const status = root?.querySelector('[data-notify-status]');
        if (!status) return;
        if (!window.Notification) {
            status.textContent = root.dataset.notifyUnavailable;
            return;
        }
        const permission = await Notification.requestPermission();
        status.textContent = permission === 'granted' ? root.dataset.notifyEnabled : root.dataset.notifyDisabled;
    });
    startAll();
})();
