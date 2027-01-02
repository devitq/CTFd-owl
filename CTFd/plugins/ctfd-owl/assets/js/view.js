CTFd._internal.challenge.data = undefined;

// Resolve the current challenge id across CTFd themes.
function getOwlChallengeId() {
    try {
        const internalId =
            CTFd &&
            CTFd._internal &&
            CTFd._internal.challenge &&
            CTFd._internal.challenge.data &&
            CTFd._internal.challenge.data.id;
        if (typeof internalId === "number" && !isNaN(internalId)) return internalId;
        if (typeof internalId === "string" && internalId && !isNaN(parseInt(internalId))) return parseInt(internalId);
    } catch (_e) {
        // ignore
    }

    try {
        const v1 = CTFd.lib.$("#challenge-id").val();
        if (v1 !== undefined && v1 !== null && String(v1).length && !isNaN(parseInt(v1))) return parseInt(v1);
    } catch (_e) {
        // ignore
    }

    try {
        const v2 = CTFd.lib.$("input[name='challenge_id']").val();
        if (v2 !== undefined && v2 !== null && String(v2).length && !isNaN(parseInt(v2))) return parseInt(v2);
    } catch (_e) {
        // ignore
    }

    try {
        const el = document && document.querySelector && document.querySelector("[data-challenge-id]");
        if (el) {
            const v3 = el.getAttribute("data-challenge-id");
            if (v3 && !isNaN(parseInt(v3))) return parseInt(v3);
        }
    } catch (_e) {
        // ignore
    }

    try {
        const h = window.location && typeof window.location.hash === "string" ? window.location.hash : "";
        if (h && h.length > 1) {
            const decoded = decodeURIComponent(h.slice(1));
            const m = decoded.match(/-(\d+)$/);
            if (m && m[1] && !isNaN(parseInt(m[1]))) {
                return parseInt(m[1]);
            }
        }
    } catch (_e) {
        // ignore
    }

    return NaN;
}

// Clears the instance countdown interval (if any).
function resetOwlTimer() {
    if (window.t !== undefined) {
        try {
            clearInterval(window.t);
        } catch (_e) {
            // ignore
        }
        window.t = undefined;
    }
}

function stopOwlPanel() {
    resetOwlTimer();
    window.owl_panel_session = undefined;
    window.owl_last_challenge_id = null;
    window.owl_manage_owner_user_id = undefined;
}

function isOwlPanelCurrent(session) {
    return session && window.owl_panel_session === session &&
        (!session.panel || (session.panel === document.getElementById("owl-panel") && session.panel.isConnected)) &&
        window.owl_last_challenge_id === session.challengeId &&
        (session.challengeId === null || session.challengeId === getOwlChallengeId());
}

function bindOwlPanelClose() {
    const previous = window.owl_panel_close_binding;
    if (previous) {
        previous.element.removeEventListener("hide.bs.modal", previous.handler);
        CTFd.lib.$(previous.element).off("hide.bs.modal.owlPanel");
    }
    const element = document.getElementById("challenge-window");
    if (!element) return;
    const handler = stopOwlPanel;
    element.addEventListener("hide.bs.modal", handler);
    CTFd.lib.$(element).on("hide.bs.modal.owlPanel", handler);
    window.owl_panel_close_binding = { element, handler };
}

function startOwlPanelCountdown(initialSeconds, renderText, session = window.owl_panel_session) {
    if (!isOwlPanelCurrent(session)) return;
    resetOwlTimer();

    let remainingSeconds = parseInt(initialSeconds);
    if (isNaN(remainingSeconds)) {
        remainingSeconds = 0;
    }

    function paint() {
        if (!isOwlPanelCurrent(session)) return false;
        const el = CTFd.lib.$("#owl-challenge-count-down")[0];
        if (!el) {
            resetOwlTimer();
            return false;
        }
        el.innerHTML = renderText(Math.max(0, remainingSeconds));
        return true;
    }

    if (!paint()) {
        return;
    }

    let syncTicks = 0;
    window.t = setInterval(function () {
        remainingSeconds -= 1;
        syncTicks += 1;

        if (!paint()) {
            return;
        }

        if (syncTicks >= 60 || remainingSeconds < 0) {
            resetOwlTimer();
            loadInfo(session);
        }
    }, 1000);
}

// Ensure notification API is available (owlShowModal/owlShowToast).
function ensureOwlModalLoaded() {
    if (typeof window.owlShowModal === "function") {
        return Promise.resolve(true);
    }
    if (ensureOwlModalLoaded._promise) {
        return ensureOwlModalLoaded._promise;
    }

    const urlRoot = CTFd.config && typeof CTFd.config.urlRoot === "string" ? CTFd.config.urlRoot : "";
    const base = `${urlRoot}/plugins/ctfd-owl/assets/js/notifications`;
    const url = `${base}/index.js`;

    ensureOwlModalLoaded._promise = new Promise((resolve) => {
        try {
            const script = document.createElement("script");
            script.src = url;
            script.defer = true;
            script.onload = () => resolve(true);
            script.onerror = () => resolve(false);
            document.head.appendChild(script);
        } catch (_e) {
            resolve(false);
        }
    }).then(() => typeof window.owlShowModal === "function");
    return ensureOwlModalLoaded._promise;
}

// Show a message via configured notifications mode (modal/toast) with an alert() fallback.
function owlShowModalSafe({ title, body, buttonText, buttonClass, variant, delay } = {}) {
    return ensureOwlModalLoaded().then(() => {
        if (typeof window.owlShowModal === "function") {
            return window.owlShowModal({ title, body, buttonText, buttonClass, variant, delay });
        }
        window.alert(`${String(title || "Info")}\n\n${String(body || "")}`);
        return Promise.resolve();
    });
}

CTFd._internal.challenge.renderer = null;
CTFd._internal.challenge.preRender = function () {};
CTFd._internal.challenge.render = null;

CTFd._internal.challenge.postRender = function () {
    stopOwlPanel();
    const session = { panel: null, challengeId: null };
    window.owl_panel_session = session;
    bindOwlPanelClose();
    window.t = setTimeout(() => loadInfo(session), 0);
    // Preload notification scripts/settings to avoid delay on first user action.
    try {
        ensureOwlModalLoaded();
    } catch (_e) {
        // ignore
    }
};

CTFd._internal.challenge.submit = function (preview) {
    var challenge_id = parseInt(CTFd.lib.$("#challenge-id").val());
    var submission = CTFd.lib.$("#challenge-input").val();

    var body = {
        challenge_id: challenge_id,
        submission: submission,
    };
    var params = {};
    if (preview) {
        params["preview"] = true;
    }

    return CTFd.api.post_challenge_attempt(params, body).then(function (response) {
        if (response.status === 429) {
            // User was ratelimited but process response
            return response;
        }
        if (response.status === 403) {
            // User is not logged in or CTF is paused.
            return response;
        }
        return response;
    });
};

function loadInfo(session = window.owl_panel_session) {
    if (!isOwlPanelCurrent(session)) return;
    // Load container info for the current challenge.
    var challenge_id = getOwlChallengeId();
    const panel = document.getElementById("owl-panel");
    if (isNaN(challenge_id) || !panel) {
        resetOwlTimer();
        window.t = setTimeout(function () {
            loadInfo(session);
        }, 100);
        return;
    }

    session.panel = panel;
    session.challengeId = challenge_id;
    resetOwlTimer();
    const readVersion = session.readVersion = (session.readVersion || 0) + 1;
    window.owl_last_challenge_id = challenge_id;
    var target = "/plugins/ctfd-owl/container?challenge_id={challenge_id}";
    target = target.replace("{challenge_id}", challenge_id);

    CTFd.fetch(target, {
        method: "GET",
        credentials: "same-origin",
        headers: {
            Accept: "application/json",
            "Content-Type": "application/json",
        },
    })
        .then(function (response) {
            if (response.status === 429) {
                // User was ratelimited but process response
                return response.json();
            }
            if (response.status === 403) {
                // User is not logged in or CTF is paused.
                return response.json();
            }
            return response.json();
        })
        .then(function (response) {
            if (!isOwlPanelCurrent(session) || session.readVersion !== readVersion) {
                return;
            }
            if (response.success === false) {
                resetOwlTimer();
                CTFd.lib
                    .$("#owl-panel")
                    .html(
                        '<h5 class="card-title">Error</h5>' +
                            '<h6 class="card-subtitle mb-2 text-muted" id="owl-challenge-count-down">' +
                            response.msg +
                            "</h6>"
                    );
            } else if (response.containers_data?.some((container) => container.status === "stopping")) {
                session.stopping = true;
                const delayed = response.containers_data.some((container) => container.cleanup_delayed);
                const existing = panel.querySelector(".owl-shutdown-status");
                if (existing) {
                    window.owlRenderShutdownStatus(delayed, existing);
                    panel.querySelector(".owl-status-read-error")?.remove();
                } else {
                    const titleText = response.instance_mode === "shared" ? "Shared Instance Info" : "Instance Info";
                    CTFd.lib.$("#owl-panel").html('<h5 class="card-title">' + titleText + '</h5><hr>');
                    panel.appendChild(window.owlRenderShutdownStatus(delayed));
                }
                window.t = setTimeout(() => loadInfo(session), 1000);
            } else if (!response.containers_data?.length || response.containers_data[0].remaining_time === undefined) {
                resetOwlTimer();
                const isShared = response.instance_mode === "shared";
                session.stopping = false;
                const titleText = isShared ? "Shared Instance Info" : "Instance Info";
                const sharedButtonText = isShared
                    ? (response.warm_available ? "Join Shared Instance" : "Start Shared Instance")
                    : "Launch";
                let extraHtml = "";
                if (response.orphaned) {
                    extraHtml = '<div class="alert alert-warning">The host is offline<br>Launch a new instance to continue</div>';
                }
                let warmRemaining = NaN;
                if (isShared && response.warm_available) {
                    warmRemaining = parseInt(response.warm_remaining_time);
                    let warmText = "Shared instance available";
                    if (typeof response.shared_active_users === "number" && response.shared_active_users > 0) {
                        warmText = "Shared instance is already running";
                    } else if (!isNaN(warmRemaining)) {
                        warmText = "Shared instance is available";
                    }
                    extraHtml =
                        '<h6 class="card-subtitle mb-2 text-muted" id="owl-challenge-count-down">' +
                        warmText +
                        "</h6>";
                } else if (isShared) {
                    extraHtml = '<h6 class="card-subtitle mb-2 text-muted">On first launch, a shared instance will be created</h6>';
                }
                CTFd.lib
                    .$("#owl-panel")
                    .html(
                        '<h5 class="card-title">' + titleText + '</h5><hr>' +
                            extraHtml +
                            '<button type="button" class="btn btn-primary card-link" id="owl-button-boot" onclick="CTFd._internal.challenge.boot()">' +
                            sharedButtonText +
                            "</button>"
                    );

                if (isShared && response.warm_available && !isNaN(warmRemaining)) {
                    startOwlPanelCountdown(warmRemaining, function (remaining) {
                        if (typeof response.shared_active_users === "number" && response.shared_active_users > 0) {
                            return "Shared instance is already running (" + remaining + "s remaining)";
                        }
                        return "Shared instance is available for " + remaining + "s";
                    });
                }
            } else {
                if (response.ip) {
                    window.owl_last_frp_ip = response.ip;
                }
                const isShared = response.instance_mode === "shared";
                session.stopping = false;
                const titleText = isShared ? "Shared Instance Info" : "Instance Info";
                const countdownClass = response.effective_mode === "teams" ? "card-subtitle mb-0 text-muted" : "card-subtitle mb-2 text-muted";
                var panel_html =
                    '<h5 class="card-title">' + titleText + '</h5><hr>' +
                    '<h6 class="' +
                    countdownClass +
                    '" id="owl-challenge-count-down">' +
                    "Remaining Time: " + response.containers_data[0].remaining_time + "s" +
                    "</h6>";

                // Shared instances metadata.
                window.owl_manage_owner_user_id = response.manage_owner_user_id;

                // Show who launched only in team visibility (All team members).
                try {
                    if (!isShared && response.effective_mode === "teams") {
                        let ownerHtml = "";
                        if (response.owner && response.owner.url && response.owner.name) {
                            ownerHtml = '<a class="text-muted" href="' + response.owner.url + '" target="_blank">' + response.owner.name + "</a>";
                        } else if (Array.isArray(response.owners) && response.owners.length > 0) {
                            ownerHtml = response.owners
                                .map((o) => '<a class="text-muted" href="' + o.url + '" target="_blank">' + o.name + "</a>")
                                .join(", ");
                        }
                        if (ownerHtml) {
                            panel_html += '<div class="mb-2 text-muted">Launched by: ' + ownerHtml + "</div>";
                        }
                    }
                } catch (_e) {
                    // ignore
                }
                if (isShared) {
                    let sharedMeta = '<div class="mb-2 text-muted">Shared instance';
                    if (typeof response.shared_active_users === "number" && !isNaN(response.shared_active_users)) {
                        sharedMeta += " (active players: " + response.shared_active_users + ")";
                    }
                    sharedMeta += "</div>";
                    panel_html += sharedMeta;
                }
                panel_html += '<p class="card-text">Services: <br/>';
                response.containers_data.forEach((container, i) => {
                    if (container.status !== "running" || container.proxy_status !== "ready") {
                        panel_html += window.owlRenderServiceStatus(container, i).outerHTML;
                        return;
                    }
                    if (!container.port) return;
                    const address = container.address || response.ip;
                    let comment = "";
                    let conntype = "";
                    let proto = "";
                    const labels = container.labels || {};
                    const fields = labels.fields || {};
                    const connType = fields.conntype || "";
                    const connComment = fields.comment || "";
                    const sshUsername = fields.ssh_username || "";
                    const sshPassword = fields.ssh_password || "";
                    const sshKey = fields.ssh_key || "";

                    if (connComment !== "") {
                        comment = "<br/><a>(" + connComment + ")</a>";
                    }

                    if (connType !== "") {
                        conntype = "(" + connType + ") ";
                    }
                    if (connType === "http") {
                        proto = "http:";
                    }
                    if (connType === "https") {
                        proto = "https:";
                    }

                    if (connType === "nc") {
                        panel_html += i + 1 + ") " + conntype + '<a target="_blank" whited>nc ' + address + " " + container.port + "</a>" + comment + "<br/>";
                    } else if (connType === "telnet") {
                        panel_html += i + 1 + ") " + conntype + '<a target="_blank" whited>telnet ' + address + " " + container.port + "</a>" + comment + "<br/>";
                    } else if (connType === "ssh") {
                        const sshUser = sshUsername && sshUsername !== "" ? sshUsername : "USERNAME";
                        if (sshKey && sshKey !== "") {
                            panel_html +=
                                i + 1 + ") " + conntype + '<a target="_blank" whited>ssh -i ' + sshKey + " " + sshUser + "@" + address + " -p " + container.port + "</a>";
                        } else {
                            panel_html += i + 1 + ") " + conntype + '<a target="_blank" whited>ssh ' + sshUser + "@" + address + " -p " + container.port + "</a>";
                            if (sshPassword && sshPassword !== "") {
                                panel_html += "<br/>Password: <code>" + sshPassword + "</code>";
                            }
                        }
                        panel_html += comment + "<br/>";
                    } else {
                        const urlAddress = address.includes(":") ? "[" + address + "]" : address;
                        panel_html +=
                            i + 1 + ") " + conntype + '<a href="' + proto + "//" + urlAddress + ":" + container.port + '" target="_blank">' + address + ":" + container.port + "</a>" + comment + "<br/>";
                    }
                });
                panel_html += "</p>";

                panel_html +=
                    '<button type="button" class="btn btn-danger card-link" id="owl-button-destroy" onclick="CTFd._internal.challenge.destroy()">' +
                    (isShared ? "Disconnect" : "Destroy") +
                    '</button>' +
                    '<button type="button" class="btn btn-success card-link" id="owl-button-renew" onclick="CTFd._internal.challenge.renew()">Renew</button>';
                CTFd.lib.$("#owl-panel").html(panel_html);
                if (response.containers_data.some((container) => container.status !== "running")) {
                    resetOwlTimer();
                    window.t = setTimeout(() => loadInfo(session), 1000);
                } else {
                    startOwlPanelCountdown(response.containers_data[0].remaining_time, function (remaining) {
                        return "Remaining Time: " + remaining + "s";
                    });
                }
            }
        })
        .catch(() => {
            if (!isOwlPanelCurrent(session) || session.readVersion !== readVersion) return;
            let error = panel.querySelector(".owl-status-read-error");
            if (!error) {
                error = document.createElement("div");
                error.className = "owl-status-read-error text-warning mt-2";
                panel.appendChild(error);
            }
            error.textContent = "Unable to update status, retrying";
            resetOwlTimer();
            window.t = setTimeout(() => loadInfo(session), 2000);
        });
}

CTFd._internal.challenge.destroy = function () {
    const session = window.owl_panel_session;
    if (!isOwlPanelCurrent(session) || session.stopping || session.destroyPending) return;
    var challenge_id = getOwlChallengeId();
    var target = "/plugins/ctfd-owl/container?challenge_id={challenge_id}";
    target = target.replace("{challenge_id}", challenge_id);
    var params = {};

    if (window.owl_manage_owner_user_id !== undefined && window.owl_manage_owner_user_id !== null) {
        target += "&owner_user_id=" + encodeURIComponent(window.owl_manage_owner_user_id);
    }

    session.destroyPending = true;
    session.readVersion = (session.readVersion || 0) + 1;
    resetOwlTimer();
    const destroyButton = document.getElementById("owl-button-destroy");
    const originalText = destroyButton.textContent;
    destroyButton.textContent = "Waiting";
    session.panel.querySelectorAll("button").forEach((button) => { button.disabled = true; });

    CTFd.fetch(target, {
        method: "DELETE",
        credentials: "same-origin",
        headers: {
            Accept: "application/json",
            "Content-Type": "application/json",
        },
        body: JSON.stringify(params),
    })
        .then(function (response) {
            if (response.status === 429) {
                // User was ratelimited but process response
                return response.json();
            }
            if (response.status === 403) {
                // User is not logged in or CTF is paused.
                return response.json();
            }
            return response.json();
        })
        .then(function (response) {
            if (!isOwlPanelCurrent(session)) return;
            session.destroyPending = false;
            if (response.success) {
                session.stopping = response.status === "stopping";
                loadInfo(session);
                if (!session.stopping) {
                    owlShowModalSafe({
                        title: "Success",
                        body: response.msg || "Instance updated",
                        variant: "success",
                        buttonText: "OK",
                        buttonClass: "btn-primary",
                    });
                }
            } else {
                destroyButton.textContent = originalText;
                session.panel.querySelectorAll("button").forEach((button) => { button.disabled = false; });
                loadInfo(session);
                owlShowModalSafe({
                    title: "Fail",
                    body: response.msg,
                    buttonText: "OK",
                    buttonClass: "btn-primary",
                });
            }
        })
        .catch(() => {
            if (!isOwlPanelCurrent(session)) return;
            session.destroyPending = false;
            loadInfo(session);
            owlShowModalSafe({ title: "Unable to confirm shutdown", body: "Checking the current instance status" });
        });
};

CTFd._internal.challenge.renew = function () {
    const session = window.owl_panel_session;
    if (!isOwlPanelCurrent(session) || session.stopping || session.destroyPending) return;
    var challenge_id = getOwlChallengeId();
    var target = "/plugins/ctfd-owl/container?challenge_id={challenge_id}";
    target = target.replace("{challenge_id}", challenge_id);
    var params = {};

    if (window.owl_manage_owner_user_id !== undefined && window.owl_manage_owner_user_id !== null) {
        target += "&owner_user_id=" + encodeURIComponent(window.owl_manage_owner_user_id);
    }

    CTFd.lib.$("#owl-button-renew")[0].innerHTML = "Waiting";
    CTFd.lib.$("#owl-button-renew")[0].disabled = true;

    CTFd.fetch(target, {
        method: "PATCH",
        credentials: "same-origin",
        headers: {
            Accept: "application/json",
            "Content-Type": "application/json",
        },
        body: JSON.stringify(params),
    })
        .then(function (response) {
            if (response.status === 429) {
                // User was ratelimited but process response
                return response.json();
            }
            if (response.status === 403) {
                // User is not logged in or CTF is paused.
                return response.json();
            }
            return response.json();
        })
        .then(function (response) {
            if (!isOwlPanelCurrent(session)) return;
            if (response.success) {
                loadInfo(session);
                owlShowModalSafe({
                    title: "Success",
                    body: response.msg || "Your instance has been renewed!",
                    buttonText: "OK",
                    buttonClass: "btn-primary",
                });
            } else {
                CTFd.lib.$("#owl-button-renew")[0].innerHTML = "Renew";
                CTFd.lib.$("#owl-button-renew")[0].disabled = false;
                owlShowModalSafe({
                    title: "Fail",
                    body: response.msg,
                    buttonText: "OK",
                    buttonClass: "btn-primary",
                });
            }
        });
};

CTFd._internal.challenge.boot = function () {
    const session = window.owl_panel_session;
    if (!isOwlPanelCurrent(session)) return;
    var challenge_id = getOwlChallengeId();
    var target = "/plugins/ctfd-owl/container?challenge_id={challenge_id}";
    target = target.replace("{challenge_id}", challenge_id);

    var params = {};

    CTFd.lib.$("#owl-button-boot")[0].innerHTML = "Waiting";
    CTFd.lib.$("#owl-button-boot")[0].disabled = true;

    CTFd.fetch(target, {
        method: "POST",
        credentials: "same-origin",
        headers: {
            Accept: "application/json",
            "Content-Type": "application/json",
        },
        body: JSON.stringify(params),
    })
        .then(function (response) {
            if (response.status === 429) {
                // User was ratelimited but process response
                return response.json();
            }
            if (response.status === 403) {
                // User is not logged in or CTF is paused.
                return response.json();
            }
            return response.json();
        })
        .then(function (response) {
            if (!isOwlPanelCurrent(session)) return;
            if (response.success) {
                loadInfo(session);
                owlShowModalSafe({
                    title: "Success",
                    body: response.msg || "Your instance has been deployed!",
                    buttonText: "OK",
                    buttonClass: "btn-primary",
                });
            } else {
                CTFd.lib.$("#owl-button-boot")[0].innerHTML = "Launch";
                CTFd.lib.$("#owl-button-boot")[0].disabled = false;
                owlShowModalSafe({
                    title: "Fail",
                    body: response.msg,
                    buttonText: "OK",
                    buttonClass: "btn-primary",
                });
            }
        });
};
