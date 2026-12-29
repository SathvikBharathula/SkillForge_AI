/**
 * SkillForge AI — Phase 5 Core Client
 * Handles auth forms, mobile navigation, URL-hash workspace view switching,
 * toast notifications, and compact Sarvam AI status badge.
 * Safe DOM creation only — zero unsafe innerHTML.
 */

(function () {
    "use strict";

    const VIEW_LABELS = {
        overview: "Overview",
        materials: "Library & Roadmaps",
        study: "Study & Practice",
        "voice-studio": "Voice Studio",
        analytics: "Analytics",
    };

    function createEl(tag, className, text) {
        const el = document.createElement(tag);
        if (className) el.className = className;
        if (text !== undefined && text !== null) el.textContent = String(text);
        return el;
    }

    function showToast(message, variant) {
        const region = document.getElementById("toastRegion");
        if (!region || !message) return;
        const cls = variant === "error" ? "toast toast-error" : variant === "success" ? "toast toast-success" : "toast";
        const toast = createEl("div", cls, message);
        toast.setAttribute("role", "status");
        region.appendChild(toast);
        setTimeout(function () {
            toast.remove();
        }, 3800);
    }

    function setAlert(el, message) {
        if (!el) return;
        el.textContent = message || "";
        el.classList.toggle("is-hidden", !message);
    }

    function setFieldError(inputEl, errorEl, message) {
        if (errorEl) errorEl.textContent = message || "";
        if (inputEl) inputEl.classList.toggle("is-invalid", Boolean(message));
    }

    function setButtonLoading(button, isLoading, loadingLabel, defaultLabel) {
        if (!button) return;
        button.disabled = isLoading;
        const label = button.querySelector(".btn-label");
        const spinner = button.querySelector(".btn-spinner");
        if (label) label.textContent = isLoading ? loadingLabel : defaultLabel;
        if (spinner) spinner.classList.toggle("is-hidden", !isLoading);
    }

    async function fetchJson(url, options) {
        const response = await fetch(url, {
            credentials: "same-origin",
            headers: {
                "Content-Type": "application/json",
                ...(options && options.headers ? options.headers : {}),
            },
            ...options,
        });
        let data = {};
        try {
            data = await response.json();
        } catch (_err) {
            data = {};
        }
        return { ok: response.ok, status: response.status, data };
    }

    /* ----------------------------------------------------------------------
       Workspace View Switcher (URL-hash synced)
       ---------------------------------------------------------------------- */
    function switchView(viewName, updateHash) {
        if (!VIEW_LABELS[viewName]) viewName = "overview";
        const views = document.querySelectorAll("[data-view]");
        if (!views.length) return;

        views.forEach(function (section) {
            section.classList.toggle("is-active", section.getAttribute("data-view") === viewName);
        });

        document.querySelectorAll(".rail-link[data-view-target]").forEach(function (btn) {
            btn.classList.toggle("is-active", btn.getAttribute("data-view-target") === viewName);
        });

        const crumb = document.getElementById("stageCrumb");
        if (crumb) crumb.textContent = VIEW_LABELS[viewName];

        if (updateHash !== false) {
            history.replaceState(null, "", `#${viewName}`);
        }

        // Close mobile rail if open
        const sidebar = document.getElementById("dashboardSidebar");
        const backdrop = document.getElementById("sidebarBackdrop");
        if (sidebar) sidebar.classList.remove("is-open");
        if (backdrop) backdrop.classList.remove("is-open");

        document.dispatchEvent(new CustomEvent("skillforge:view-changed", { detail: { view: viewName } }));
        window.scrollTo({ top: 0, behavior: "auto" });
    }

    window.SkillForgeUI = {
        showToast,
        switchView,
    };

    function initWorkspaceNavigation() {
        if (!document.getElementById("appShell")) return;

        document.addEventListener("click", function (ev) {
            const trigger = ev.target.closest("[data-view-target]");
            if (!trigger) return;
            const target = trigger.getAttribute("data-view-target");
            if (target) {
                ev.preventDefault();
                switchView(target);
            }
        });

        const initialHash = (window.location.hash || "").replace("#", "");
        if (VIEW_LABELS[initialHash]) {
            switchView(initialHash, false);
        }
        window.addEventListener("hashchange", function () {
            const next = (window.location.hash || "").replace("#", "");
            if (VIEW_LABELS[next]) switchView(next, false);
        });
    }

    /* ----------------------------------------------------------------------
       Landing nav, reveals & password toggles
       ---------------------------------------------------------------------- */
    function initLandingNavigation() {
        const toggle = document.getElementById("navToggle");
        const nav = document.getElementById("primaryNav");
        if (!toggle || !nav) return;

        toggle.addEventListener("click", function () {
            const isOpen = nav.classList.toggle("is-open");
            toggle.setAttribute("aria-expanded", String(isOpen));
        });
        nav.querySelectorAll("a").forEach(function (link) {
            link.addEventListener("click", function () {
                nav.classList.remove("is-open");
                toggle.setAttribute("aria-expanded", "false");
            });
        });
    }

    function initScrollReveal() {
        const nodes = document.querySelectorAll(".reveal");
        if (!nodes.length) return;
        if (!("IntersectionObserver" in window)) {
            nodes.forEach(function (n) { n.classList.add("is-visible"); });
            return;
        }
        const observer = new IntersectionObserver(
            function (entries) {
                entries.forEach(function (entry) {
                    if (entry.isIntersecting) {
                        entry.target.classList.add("is-visible");
                        observer.unobserve(entry.target);
                    }
                });
            },
            { threshold: 0.1 }
        );
        nodes.forEach(function (n) { observer.observe(n); });
    }

    function initPasswordToggles() {
        document.querySelectorAll("[data-toggle-password]").forEach(function (button) {
            button.addEventListener("click", function () {
                const input = document.getElementById(button.getAttribute("data-toggle-password"));
                if (!input) return;
                const showing = input.type === "text";
                input.type = showing ? "password" : "text";
                button.textContent = showing ? "Show" : "Hide";
                button.setAttribute("aria-label", showing ? "Show password" : "Hide password");
            });
        });
    }

    /* ----------------------------------------------------------------------
       Auth Forms
       ---------------------------------------------------------------------- */
    function initLoginForm() {
        const form = document.getElementById("loginForm");
        if (!form) return;

        const emailInput = document.getElementById("loginEmail");
        const passwordInput = document.getElementById("loginPassword");
        const emailError = document.getElementById("loginEmailError");
        const passwordError = document.getElementById("loginPasswordError");
        const alertBox = document.getElementById("loginAlert");
        const submitBtn = document.getElementById("loginSubmitBtn");

        form.addEventListener("submit", async function (event) {
            event.preventDefault();
            setAlert(alertBox, "");
            setFieldError(emailInput, emailError, "");
            setFieldError(passwordInput, passwordError, "");

            const email = emailInput.value.trim();
            const password = passwordInput.value;
            let hasError = false;
            if (!email) { setFieldError(emailInput, emailError, "Email address is required."); hasError = true; }
            if (!password) { setFieldError(passwordInput, passwordError, "Password is required."); hasError = true; }
            if (hasError) return;

            setButtonLoading(submitBtn, true, "Signing in...", "Sign In");
            try {
                const result = await fetchJson("/api/login", {
                    method: "POST",
                    body: JSON.stringify({ email, password }),
                });
                if (result.ok) {
                    window.location.href = "/dashboard";
                    return;
                }
                setAlert(alertBox, result.data.message || "Invalid email or password.");
            } catch (_err) {
                setAlert(alertBox, "Network error while signing in. Please try again.");
            } finally {
                setButtonLoading(submitBtn, false, "Signing in...", "Sign In");
            }
        });
    }

    function initRegisterForm() {
        const form = document.getElementById("registerForm");
        if (!form) return;

        const usernameInput = document.getElementById("registerUsername");
        const emailInput = document.getElementById("registerEmail");
        const passwordInput = document.getElementById("registerPassword");
        const confirmInput = document.getElementById("registerConfirmPassword");
        const usernameError = document.getElementById("registerUsernameError");
        const emailError = document.getElementById("registerEmailError");
        const passwordError = document.getElementById("registerPasswordError");
        const confirmError = document.getElementById("registerConfirmPasswordError");
        const alertBox = document.getElementById("registerAlert");
        const submitBtn = document.getElementById("registerSubmitBtn");

        form.addEventListener("submit", async function (event) {
            event.preventDefault();
            setAlert(alertBox, "");
            setFieldError(usernameInput, usernameError, "");
            setFieldError(emailInput, emailError, "");
            setFieldError(passwordInput, passwordError, "");
            setFieldError(confirmInput, confirmError, "");

            const username = usernameInput.value.trim();
            const email = emailInput.value.trim();
            const password = passwordInput.value;
            const confirmPassword = confirmInput.value;
            let hasError = false;
            if (!username) { setFieldError(usernameInput, usernameError, "Username is required."); hasError = true; }
            if (!email) { setFieldError(emailInput, emailError, "Email address is required."); hasError = true; }
            if (!password || password.length < 8) {
                setFieldError(passwordInput, passwordError, "Password must be at least 8 characters long.");
                hasError = true;
            }
            if (password !== confirmPassword) {
                setFieldError(confirmInput, confirmError, "Passwords do not match.");
                hasError = true;
            }
            if (hasError) return;

            setButtonLoading(submitBtn, true, "Creating account...", "Create Account");
            try {
                const result = await fetchJson("/api/register", {
                    method: "POST",
                    body: JSON.stringify({ username, email, password }),
                });
                if (result.ok) {
                    window.location.href = "/dashboard";
                    return;
                }
                const errs = result.data.errors || {};
                if (errs.username) setFieldError(usernameInput, usernameError, errs.username);
                if (errs.email) setFieldError(emailInput, emailError, errs.email);
                if (errs.password) setFieldError(passwordInput, passwordError, errs.password);
                setAlert(alertBox, result.data.message || "Could not create your account.");
            } catch (_err) {
                setAlert(alertBox, "Network error while creating your account. Please try again.");
            } finally {
                setButtonLoading(submitBtn, false, "Creating account...", "Create Account");
            }
        });
    }

    /* ----------------------------------------------------------------------
       Dashboard Mobile Rail, Logout & Compact AI Status
       ---------------------------------------------------------------------- */
    function initRailDrawer() {
        const sidebar = document.getElementById("dashboardSidebar");
        const backdrop = document.getElementById("sidebarBackdrop");
        const openBtn = document.getElementById("sidebarOpen");
        const closeBtn = document.getElementById("sidebarClose");
        if (!sidebar || !backdrop) return;

        function setOpen(open) {
            sidebar.classList.toggle("is-open", open);
            backdrop.classList.toggle("is-open", open);
        }
        if (openBtn) openBtn.addEventListener("click", function () { setOpen(true); });
        if (closeBtn) closeBtn.addEventListener("click", function () { setOpen(false); });
        backdrop.addEventListener("click", function () { setOpen(false); });
    }

    function initLogout() {
        const logoutBtn = document.getElementById("logoutBtn");
        if (!logoutBtn) return;
        logoutBtn.addEventListener("click", async function () {
            logoutBtn.disabled = true;
            try {
                await fetchJson("/api/logout", { method: "POST" });
            } finally {
                window.location.href = "/login";
            }
        });
    }

    async function loadCompactAiStatus() {
        const pill = document.getElementById("aiStatusPill");
        const label = document.getElementById("aiStatusLabel");
        const modelsEl = document.getElementById("aiModelsText");
        if (!pill || !label) return;
        try {
            const result = await fetchJson("/api/ai/status", { method: "GET" });
            if (!result.ok || !result.data.ai) {
                label.textContent = "Offline";
                return;
            }
            const ai = result.data.ai;
            const m = ai.models || {};
            if (modelsEl) {
                modelsEl.textContent = [m.chat, m.stt, m.tts].filter(Boolean).join(" · ");
            }
            pill.classList.toggle("is-ready", Boolean(ai.configured));
            pill.classList.toggle("is-missing", !ai.configured);
            label.textContent = ai.configured ? "Ready" : "No Key";
        } catch (_err) {
            label.textContent = "Error";
        }
    }

    document.addEventListener("DOMContentLoaded", function () {
        initLandingNavigation();
        initScrollReveal();
        initPasswordToggles();
        initLoginForm();
        initRegisterForm();
        initWorkspaceNavigation();
        initRailDrawer();
        initLogout();
        loadCompactAiStatus();
    });
})();
