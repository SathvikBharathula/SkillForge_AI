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

    /* ----------------------------------------------------------------------
       Phase 2: Sarvam AI Playground (safe DOM rendering only — no innerHTML)
       ---------------------------------------------------------------------- */
    function initAiTabs() {
        const tabs = document.querySelectorAll("[data-ai-tab]");
        const panels = document.querySelectorAll("[data-ai-panel]");
        if (!tabs.length) return;

        tabs.forEach(function (tab) {
            tab.addEventListener("click", function () {
                const target = tab.getAttribute("data-ai-tab");
                tabs.forEach(function (t) {
                    const active = t === tab;
                    t.classList.toggle("is-active", active);
                    t.setAttribute("aria-selected", String(active));
                });
                panels.forEach(function (panel) {
                    panel.classList.toggle("is-hidden", panel.getAttribute("data-ai-panel") !== target);
                });
            });
        });
    }

    async function loadAiStatus() {
        const pill = document.getElementById("aiStatusPill");
        const label = document.getElementById("aiStatusLabel");
        const chatEl = document.getElementById("aiChatModel");
        const sttEl = document.getElementById("aiSttModel");
        const ttsEl = document.getElementById("aiTtsModel");
        if (!pill || !label) return;

        try {
            const result = await fetchJson("/api/ai/status", { method: "GET" });
            if (!result.ok || !result.data.ai) {
                label.textContent = "Status unavailable";
                return;
            }
            const info = result.data.ai;
            const models = info.models || {};
            if (chatEl) chatEl.textContent = models.chat || "—";
            if (sttEl) sttEl.textContent = models.stt || "—";
            if (ttsEl) ttsEl.textContent = models.tts || "—";

            pill.classList.toggle("is-ready", Boolean(info.configured));
            pill.classList.toggle("is-missing", !info.configured);
            label.textContent = info.configured
                ? "Sarvam AI Configured"
                : "API Key Not Configured";
        } catch (_err) {
            label.textContent = "Status check failed";
        }
    }

    function appendTextBlock(container, heading, text) {
        const block = createEl("div", "ai-block");
        block.appendChild(createEl("h4", "", heading));
        block.appendChild(createEl("p", "", text));
        container.appendChild(block);
    }

    function appendChipBlock(container, heading, items) {
        const block = createEl("div", "ai-block");
        block.appendChild(createEl("h4", "", heading));
        const list = createEl("div", "ai-chip-list");
        (items || []).forEach(function (item) {
            list.appendChild(createEl("span", "tag tag-teal", item));
        });
        if (!items || !items.length) {
            list.appendChild(createEl("span", "empty-note", "None"));
        }
        block.appendChild(list);
        container.appendChild(block);
    }

    function appendBulletBlock(container, heading, items) {
        const block = createEl("div", "ai-block");
        block.appendChild(createEl("h4", "", heading));
        const ul = createEl("ul", "ai-bullet-list");
        (items || []).forEach(function (item) {
            ul.appendChild(createEl("li", "", item));
        });
        block.appendChild(ul);
        container.appendChild(block);
    }

    function initAiExplainForm() {
        const form = document.getElementById("aiExplainForm");
        if (!form) return;

        const topicInput = document.getElementById("aiExplainTopic");
        const langSelect = document.getElementById("aiExplainLanguage");
        const contextInput = document.getElementById("aiExplainContext");
        const btn = document.getElementById("aiExplainBtn");
        const errorBox = document.getElementById("aiExplainError");
        const output = document.getElementById("aiExplainOutput");

        form.addEventListener("submit", async function (event) {
            event.preventDefault();
            setAlert(errorBox, "");
            output.textContent = "";
            output.classList.add("is-hidden");

            const topic = topicInput.value.trim();
            if (!topic) {
                setAlert(errorBox, "Please enter a topic to explain.");
                return;
            }

            setButtonLoading(btn, true, "Generating...", "Generate Explanation");
            try {
                const result = await fetchJson("/api/ai/explain", {
                    method: "POST",
                    body: JSON.stringify({
                        topic,
                        language: langSelect.value,
                        context: contextInput.value.trim(),
                    }),
                });
                if (!result.ok) {
                    setAlert(errorBox, result.data.message || "Could not generate explanation.");
                    return;
                }
                const exp = result.data.explanation || {};
                appendTextBlock(output, "Simple Explanation", exp.simple_explanation || "");
                appendTextBlock(output, "Technical Explanation", exp.technical_explanation || "");
                appendTextBlock(output, "Practical Example", exp.practical_example || "");
                appendChipBlock(output, "Important Concepts", exp.important_concepts || []);
                appendTextBlock(output, "Short Recap", exp.short_recap || "");
                output.classList.remove("is-hidden");
            } catch (_err) {
                setAlert(errorBox, "Network error while requesting explanation.");
            } finally {
                setButtonLoading(btn, false, "Generating...", "Generate Explanation");
            }
        });
    }

    function initAiQuestionsForm() {
        const form = document.getElementById("aiQuestionsForm");
        if (!form) return;

        const topicInput = document.getElementById("aiQuestionsTopic");
        const diffSelect = document.getElementById("aiQuestionsDifficulty");
        const countInput = document.getElementById("aiQuestionsCount");
        const contextInput = document.getElementById("aiQuestionsContext");
        const btn = document.getElementById("aiQuestionsBtn");
        const errorBox = document.getElementById("aiQuestionsError");
        const output = document.getElementById("aiQuestionsOutput");

        form.addEventListener("submit", async function (event) {
            event.preventDefault();
            setAlert(errorBox, "");
            output.textContent = "";
            output.classList.add("is-hidden");

            const topic = topicInput.value.trim();
            const count = Number.parseInt(countInput.value, 10);
            if (!topic) {
                setAlert(errorBox, "Please enter a topic.");
                return;
            }
            if (Number.isNaN(count) || count < 1 || count > 5) {
                setAlert(errorBox, "Please choose a count between 1 and 5.");
                return;
            }

            setButtonLoading(btn, true, "Generating...", "Generate Questions");
            try {
                const result = await fetchJson("/api/ai/questions", {
                    method: "POST",
                    body: JSON.stringify({
                        topic,
                        difficulty: diffSelect.value,
                        count,
                        context: contextInput.value.trim(),
                    }),
                });
                if (!result.ok) {
                    setAlert(errorBox, result.data.message || "Could not generate questions.");
                    return;
                }
                const questions = (result.data.data && result.data.data.questions) || [];
                questions.forEach(function (q, index) {
                    const card = createEl("article", "ai-question-card");
                    card.appendChild(createEl("h4", "", `Q${index + 1}. ${q.question}`));
                    appendChipBlock(card, "Expected Concepts", q.expected_concepts || []);
                    appendBulletBlock(card, "Reference Points", q.reference_points || []);
                    output.appendChild(card);
                });
                output.classList.remove("is-hidden");
            } catch (_err) {
                setAlert(errorBox, "Network error while generating questions.");
            } finally {
                setButtonLoading(btn, false, "Generating...", "Generate Questions");
            }
        });
    }

    function initAiEvaluateForm() {
        const form = document.getElementById("aiEvaluateForm");
        if (!form) return;

        const questionInput = document.getElementById("aiEvalQuestion");
        const conceptsInput = document.getElementById("aiEvalConcepts");
        const langSelect = document.getElementById("aiEvalLanguage");
        const answerInput = document.getElementById("aiEvalAnswer");
        const btn = document.getElementById("aiEvaluateBtn");
        const errorBox = document.getElementById("aiEvaluateError");
        const output = document.getElementById("aiEvaluateOutput");

        form.addEventListener("submit", async function (event) {
            event.preventDefault();
            setAlert(errorBox, "");
            output.textContent = "";
            output.classList.add("is-hidden");

            const question = questionInput.value.trim();
            const expectedConcepts = conceptsInput.value
                .split(",")
                .map(function (part) { return part.trim(); })
                .filter(Boolean);
            const studentAnswer = answerInput.value.trim();

            if (!question || !expectedConcepts.length || !studentAnswer) {
                setAlert(errorBox, "Please fill in the question, expected concepts, and student answer.");
                return;
            }

            setButtonLoading(btn, true, "Evaluating...", "Evaluate Answer");
            try {
                const result = await fetchJson("/api/ai/evaluate", {
                    method: "POST",
                    body: JSON.stringify({
                        question,
                        expected_concepts: expectedConcepts,
                        student_answer: studentAnswer,
                        language: langSelect.value,
                    }),
                });
                if (!result.ok) {
                    setAlert(errorBox, result.data.message || "Could not evaluate answer.");
                    return;
                }
                const ev = result.data.evaluation || {};
                const scoreGrid = createEl("div", "ai-score-grid");
                [
                    { label: "Overall", value: `${ev.overall_score ?? 0}/100`, overall: true },
                    { label: "Correctness", value: `${ev.correctness_score ?? 0}` },
                    { label: "Coverage", value: `${ev.concept_coverage_score ?? 0}` },
                    { label: "Accuracy", value: `${ev.technical_accuracy_score ?? 0}` },
                    { label: "Clarity", value: `${ev.clarity_score ?? 0}` },
                ].forEach(function (entry) {
                    const box = createEl("div", entry.overall ? "ai-score-box is-overall" : "ai-score-box");
                    box.appendChild(createEl("strong", "", entry.value));
                    box.appendChild(createEl("span", "", entry.label));
                    scoreGrid.appendChild(box);
                });
                output.appendChild(scoreGrid);
                appendTextBlock(output, "Concept Coverage", ev.concept_coverage || "");
                appendChipBlock(output, "Missing Concepts", ev.missing_concepts || []);
                appendTextBlock(output, "Technical Accuracy", ev.technical_accuracy || "");
                appendTextBlock(output, "Clarity", ev.clarity || "");
                appendBulletBlock(output, "Improvement Suggestions", ev.improvement_suggestions || []);
                output.classList.remove("is-hidden");
            } catch (_err) {
                setAlert(errorBox, "Network error while evaluating answer.");
            } finally {
                setButtonLoading(btn, false, "Evaluating...", "Evaluate Answer");
            }
        });
    }

    function initAiPlayground() {
        if (!document.getElementById("ai-playground")) return;
        initAiTabs();
        loadAiStatus();
        initAiExplainForm();
        initAiQuestionsForm();
        initAiEvaluateForm();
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
        initAiPlayground();
    });
})();
