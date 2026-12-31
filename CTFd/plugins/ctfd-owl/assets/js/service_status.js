(function () {
    const states = {
        pending: ["Queued", "secondary"],
        starting: ["Starting", "info"],
        running: ["Running", "success"],
        created: ["Created", "info"],
        restarting: ["Restarting", "warning"],
        healthy: ["Healthy", "success"],
        unhealthy: ["Unhealthy", "danger"],
        completed: ["Completed", "success"],
        ready: ["Ready", "success"],
        stopping: ["Stopping", "warning"],
        stopped: ["Stopped", "secondary"],
        removing: ["Removing", "warning"],
        degraded: ["Degraded", "warning"],
        failed: ["Failed", "danger"],
        error: ["Error", "danger"],
        dead: ["Stopped", "danger"],
        exited: ["Exited", "warning"],
        paused: ["Paused", "warning"],
        missing: ["Missing", "secondary"],
        orphaned: ["Host offline", "danger"],
        unknown: ["Unknown", "secondary"],
    };

    function badge([label, tone]) {
        const element = document.createElement("span");
        const color = tone === "warning" || tone === "info" ? "dark" : "white";
        element.className = `badge badge-${tone} bg-${tone} text-${color}`;
        element.textContent = label;
        return element;
    }

    window.owlRenderServiceStatus = function (service, index) {
        const group = document.createElement("span");
        group.className = "owl-service-status border rounded p-2 mb-2";
        group.setAttribute("role", "group");
        group.setAttribute("aria-label", `Service ${index + 1} status`);

        const header = document.createElement("span");
        header.className = "owl-status-header";
        const name = document.createElement("strong");
        name.textContent = `Service ${index + 1}`;
        header.appendChild(name);
        const summary = service.status === "running" && !["ready", "disabled"].includes(service.proxy_status)
            ? ["Connecting", "info"]
            : states[service.status] || states.unknown;
        const summaryBadge = badge(summary);
        summaryBadge.classList.add("owl-status-summary");
        header.appendChild(summaryBadge);
        group.appendChild(header);

        const stages = document.createElement("span");
        stages.className = "owl-status-stages";
        const starting = ["pending", "starting"].includes(service.status);
        const health = service.health_status === "none"
            ? ["No healthcheck", "secondary"]
            : service.health_status === "starting"
                ? ["Checking", "info"]
                : (!service.health_status || service.health_status === "unknown") && starting
                    ? ["Waiting", "secondary"]
                    : states[service.health_status] || states.unknown;
        const proxy = service.proxy_status === "disabled"
            ? ["Not required", "secondary"]
            : service.proxy_status === "pending"
                ? ["Waiting", "secondary"]
                : states[service.proxy_status] || states.unknown;
        for (const [label, state] of [
            ["Docker", states[service.docker_status] || states.unknown],
            ["Health", health],
            ["FRP", proxy],
        ]) {
            const stage = document.createElement("span");
            stage.className = "owl-status-stage";
            stage.dataset.owlStatus = label.toLowerCase();
            const caption = document.createElement("span");
            caption.className = "text-muted";
            caption.textContent = label;
            stage.appendChild(caption);
            stage.appendChild(badge(state));
            stages.appendChild(stage);
        }
        group.appendChild(stages);
        return group;
    };
})();
