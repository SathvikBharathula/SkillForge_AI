/**
 * SkillForge AI — Phase 1 Client-Side Interactions
 * Vanilla JavaScript using the Fetch API. Contains no API keys or secrets.
 */

(function () {
    "use strict";

    function createEl(tag, className, text) {
        const el = document.createElement(tag);
        if (className) {
            el.className = className;
        }
        if (text !== undefined && text !== null) {
            el.textContent = String(text);
        }
        return el;
    }

    function setAlert(el, message) {
        if (!el) return;
        if (!message) {
            el.textContent = "";
            el.classList.add("is-hidden");
            return;
        }
        el.textContent = message;
        el.classList.remove("is-hidden");
    }

    function setFieldError(inputEl, errorEl, message) {
        if (errorEl) {
            errorEl.textContent = message || "";
        }
        if (inputEl) {
            inputEl.classList.toggle("is-invalid", Boolean(message));
        }
    }

    function setButtonLoading(button, isLoading, loadingLabel, defaultLabel) {
        if (!button) return;
        button.disabled = isLoading;
        const label = button.querySelector(".btn-label");
        const spinner = button.querySelector(".btn-spinner");
        if (label) {
            label.textContent = isLoading ? loadingLabel : defaultLabel;
        }
        if (spinner) {
            spinner.classList.toggle("is-hidden", !isLoading);
        }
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
       Landing page navigation & reveal animations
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
            nodes.forEach(function (node) {
                node.classList.add("is-visible");
            });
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
            { threshold: 0.12 }
        );

        nodes.forEach(function (node) {
            observer.observe(node);
        });
    }

    /* ----------------------------------------------------------------------
       Password visibility toggles
       ---------------------------------------------------------------------- */
    function initPasswordToggles() {
        document.querySelectorAll("[data-toggle-password]").forEach(function (button) {
            button.addEventListener("click", function () {
                const targetId = button.getAttribute("data-toggle-password");
                const input = targetId ? document.getElementById(targetId) : null;
                if (!input) return;

                const showing = input.type === "text";
                input.type = showing ? "password" : "text";
                button.textContent = showing ? "Show" : "Hide";
                button.setAttribute("aria-label", showing ? "Show password" : "Hide password");
            });
        });
    }

    /* ----------------------------------------------------------------------
       Login form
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

            if (!email) {
                setFieldError(emailInput, emailError, "Email address is required.");
                hasError = true;
            }
            if (!password) {
                setFieldError(passwordInput, passwordError, "Password is required.");
                hasError = true;
            }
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

                setAlert(alertBox, result.data.message || "Unable to sign in. Please check your credentials.");
            } catch (_err) {
                setAlert(alertBox, "Network error while signing in. Please try again.");
            } finally {
                setButtonLoading(submitBtn, false, "Signing in...", "Sign In");
            }
        });
    }

    /* ----------------------------------------------------------------------
       Registration form
       ---------------------------------------------------------------------- */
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

            if (!username) {
                setFieldError(usernameInput, usernameError, "Username is required.");
                hasError = true;
            }
            if (!email) {
                setFieldError(emailInput, emailError, "Email address is required.");
                hasError = true;
            }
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

                const fieldErrors = result.data.errors || {};
                if (fieldErrors.username) {
                    setFieldError(usernameInput, usernameError, fieldErrors.username);
                }
                if (fieldErrors.email) {
                    setFieldError(emailInput, emailError, fieldErrors.email);
                }
                if (fieldErrors.password) {
                    setFieldError(passwordInput, passwordError, fieldErrors.password);
                }
                setAlert(alertBox, result.data.message || "Could not create your account.");
            } catch (_err) {
                setAlert(alertBox, "Network error while creating your account. Please try again.");
            } finally {
                setButtonLoading(submitBtn, false, "Creating account...", "Create Account");
            }
        });
    }

    /* ----------------------------------------------------------------------
       Dashboard sidebar, logout & data hydration
       ---------------------------------------------------------------------- */
    function initDashboardSidebar() {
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

        sidebar.querySelectorAll("a.sidebar-link").forEach(function (link) {
            link.addEventListener("click", function () {
                sidebar.querySelectorAll("a.sidebar-link").forEach(function (item) {
                    item.classList.remove("is-active");
                });
                link.classList.add("is-active");
                setOpen(false);
            });
        });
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

    function renderProgressSection(progress) {
        const ring = document.getElementById("progressRing");
        const overallValue = document.getElementById("overallCompletionValue");
        const weeklyLabel = document.getElementById("weeklyHoursLabel");
        const breakdownContainer = document.getElementById("progressBreakdown");

        if (!progress) return;
        const pct = Math.max(0, Math.min(100, Number(progress.overall_completion) || 0));
        if (ring) {
            const degrees = Math.round((pct / 100) * 360);
            ring.style.background = `conic-gradient(var(--accent-teal) ${degrees}deg, rgba(148, 179, 224, 0.14) ${degrees}deg)`;
            ring.setAttribute("aria-label", `Overall progress ${pct}%`);
        }
        if (overallValue) overallValue.textContent = `${pct}%`;
        if (weeklyLabel) {
            weeklyLabel.textContent = `${progress.completed_hours} / ${progress.weekly_target_hours} hrs`;
        }

        if (breakdownContainer) {
            breakdownContainer.innerHTML = "";
            (progress.breakdown || []).forEach(function (entry) {
                const item = createEl("div", "breakdown-item");
                const meta = createEl("div", "breakdown-meta");
                meta.appendChild(createEl("span", "", entry.label));
                meta.appendChild(createEl("span", "", `${entry.percent}%`));

                const track = createEl("div", "progress-track");
                const fill = createEl("div", "progress-fill");
                fill.style.width = `${Math.max(0, Math.min(100, Number(entry.percent) || 0))}%`;
                track.appendChild(fill);

                item.appendChild(meta);
                item.appendChild(track);
                breakdownContainer.appendChild(item);
            });
        }
    }

    function renderActivePaths(paths) {
        const container = document.getElementById("activePathsList");
        if (!container) return;

        container.innerHTML = "";
        if (!paths || !paths.length) {
            container.appendChild(createEl("p", "empty-note", "No active learning paths yet."));
            return;
        }

        paths.forEach(function (path) {
            const card = createEl("article", "path-item");
            const top = createEl("div", "path-top");

            const info = createEl("div");
            info.appendChild(createEl("div", "path-title", path.title));
            info.appendChild(
                createEl(
                    "div",
                    "path-meta",
                    `${path.category} · ${path.language} · ${path.completed_modules}/${path.total_modules} modules`
                )
            );

            const pct = Math.max(0, Math.min(100, Number(path.progress_percent) || 0));
            top.appendChild(info);
            top.appendChild(createEl("span", "path-pct", `${pct}%`));

            const track = createEl("div", "progress-track");
            const fill = createEl("div", "progress-fill");
            fill.style.width = `${pct}%`;
            track.appendChild(fill);

            card.appendChild(top);
            card.appendChild(track);
            container.appendChild(card);
        });
    }

    function renderAssessments(assessments) {
        const tbody = document.getElementById("recentAssessmentsBody");
        if (!tbody) return;

        tbody.innerHTML = "";
        if (!assessments || !assessments.length) {
            const row = createEl("tr");
            const cell = createEl("td", "empty-note", "No assessments yet.");
            cell.colSpan = 4;
            row.appendChild(cell);
            tbody.appendChild(row);
            return;
        }

        assessments.forEach(function (item) {
            const row = createEl("tr");
            row.appendChild(createEl("td", "cell-title", item.title));
            row.appendChild(createEl("td", "", item.mode));
            row.appendChild(createEl("td", "", item.score !== null && item.score !== undefined ? `${item.score}%` : "—"));

            const statusCell = createEl("td");
            let chipClass = "status-chip";
            if (item.status === "Reviewed") chipClass += " status-chip-blue";
            if (item.status === "Scheduled") chipClass += " status-chip-muted";
            statusCell.appendChild(createEl("span", chipClass, item.status));
            row.appendChild(statusCell);

            tbody.appendChild(row);
        });
    }

    function renderNextSteps(steps) {
        const container = document.getElementById("recommendedStepsList");
        if (!container) return;

        container.innerHTML = "";
        if (!steps || !steps.length) {
            container.appendChild(createEl("p", "empty-note", "No recommendations available right now."));
            return;
        }

        steps.forEach(function (step) {
            const card = createEl("article", "next-step-card");
            const head = createEl("div", "next-step-head");
            head.appendChild(createEl("h3", "next-step-title", step.title));
            head.appendChild(createEl("span", "pill-tag", step.tag));
            card.appendChild(head);
            card.appendChild(createEl("p", "next-step-desc", step.description));
            container.appendChild(card);
        });
    }

    async function initDashboard() {
        const root = document.getElementById("dashboardRoot");
        if (!root) return;

        const alertBox = document.getElementById("dashboardAlert");
        try {
            const result = await fetchJson("/api/dashboard", { method: "GET" });
            if (result.status === 401) {
                window.location.href = "/login";
                return;
            }
            if (!result.ok) {
                setAlert(alertBox, result.data.message || "Unable to load dashboard data.");
                return;
            }

            const payload = result.data;
            if (payload.user) {
                const greeting = document.getElementById("greetingUsername");
                const sideName = document.getElementById("sidebarUsername");
                const sideEmail = document.getElementById("sidebarEmail");
                const avatar = document.getElementById("userAvatar");
                if (greeting) greeting.textContent = payload.user.username;
                if (sideName) sideName.textContent = payload.user.username;
                if (sideEmail) sideEmail.textContent = payload.user.email;
                if (avatar && payload.user.username) {
                    avatar.textContent = payload.user.username.charAt(0).toUpperCase();
                }
            }

            const summary = payload.summary || {};
            const activeEl = document.getElementById("metricActivePaths");
            const completedEl = document.getElementById("metricCompletedModules");
            const completedMeta = document.getElementById("metricModulesMeta");
            const streakEl = document.getElementById("metricStreak");
            const readinessEl = document.getElementById("metricReadiness");

            if (activeEl) activeEl.textContent = String(summary.active_paths ?? 0);
            if (completedEl) completedEl.textContent = String(summary.completed_modules ?? 0);
            if (completedMeta) completedMeta.textContent = `of ${summary.total_modules ?? 0} planned modules`;
            if (streakEl) streakEl.textContent = `${summary.practice_streak_days ?? 0} days`;
            if (readinessEl) readinessEl.textContent = `${summary.readiness_score ?? 0}%`;

            renderProgressSection(payload.learning_progress);
            renderActivePaths(payload.active_learning_paths);
            renderAssessments(payload.recent_assessments);
            renderNextSteps(payload.recommended_next_steps);
        } catch (_err) {
            setAlert(alertBox, "Network error while loading your dashboard. Please refresh the page.");
        }
    }

    document.addEventListener("DOMContentLoaded", function () {
        initLandingNavigation();
        initScrollReveal();
        initPasswordToggles();
        initLoginForm();
        initRegisterForm();
        initDashboardSidebar();
        initLogout();
        initDashboard();
    });
})();
