const $ = CTFd.lib.$;

function update_configs(event) {
    event.preventDefault();
    const obj = $(this).serializeJSON();
    const target = "/plugins/ctfd-owl/admin/settings";
    const message = document.getElementById("owl-config-message");
    const buttons = $(this).find('[type="submit"]');
    message.className = "alert alert-info";
    message.textContent = "Saving";
    buttons.prop("disabled", true);

    var params = {};

    Object.keys(obj).forEach(function (x) {
        let v = obj[x];

        // When multiple inputs share the same name (e.g. hidden=false + checkbox=true),
        if (Array.isArray(v)) {
            // If any value is "true", treat as true; else if any is "false", treat as false; else take last.
            if (v.includes("true")) {
                v = "true";
            } else if (v.includes("false")) {
                v = "false";
            } else {
                v = v.length ? v[v.length - 1] : "";
            }
        }

        if (v === "true") {
            params[x] = true;
        } else if (v === "false") {
            params[x] = false;
        } else {
            params[x] = v;
        }
    });

    CTFd.fetch(target, {
        method: "PATCH",
        credentials: "same-origin",
        headers: {
            Accept: "application/json",
            "Content-Type": "application/json",
        },
        body: JSON.stringify(params),
    })
        .then(async function (response) {
            const data = await response.json();
            if (!response.ok || !data.success) {
                throw new Error(data.msg || "Unable to save settings");
            }
            window.location.reload();
        })
        .catch(function (error) {
            message.className = "alert alert-danger";
            message.textContent = error.message || "Unable to save settings";
            message.scrollIntoView({ block: "nearest" });
        })
        .finally(function () {
            buttons.prop("disabled", false);
        });
}

$(() => {
    $(".config-section > form:not(.form-upload)").submit(update_configs);
});
