(() => {
    const root = "/plugins/ctfd-owl/admin/hosts";
    const editor = document.getElementById("owl-host-yaml");
    const message = document.getElementById("owl-host-message");

    async function send(path, method, body, reload = true) {
        message.className = "alert alert-info";
        message.textContent = "Working";
        try {
            const response = await CTFd.fetch(root + path, {
                method,
                headers: { "Content-Type": "application/json", Accept: "application/json" },
                body: JSON.stringify(body || {}),
            });
            const result = await response.json();
            if (!response.ok || !result.success) throw new Error(result.msg || "Request failed");
            if (reload) window.location.reload();
            message.className = "alert alert-success";
            message.textContent = "Configuration is valid";
        } catch (error) {
            message.className = "alert alert-danger";
            message.textContent = error.message;
        }
    }

    document.getElementById("owl-host-file").addEventListener("change", async (event) => {
        if (event.target.files[0]) editor.value = await event.target.files[0].text();
    });
    document.getElementById("owl-host-validate").addEventListener("click", () => send("/apply?validate=true", "POST", { yaml: editor.value }, false));
    document.getElementById("owl-host-apply").addEventListener("click", () => send("/apply", "POST", { yaml: editor.value }));
    document.getElementById("owl-host-reload").addEventListener("click", () => send("/reload", "POST"));
    document.querySelectorAll(".owl-host-action").forEach((button) => {
        button.addEventListener("click", () => {
            const { key, action } = button.dataset;
            send("/" + encodeURIComponent(key) + (action === "delete" ? "" : "/" + action), action === "delete" ? "DELETE" : "POST");
        });
    });
})();
