/**
 * SkillForge AI — Phase 5 Unified Learning, Overview & Analytics Controller
 * Pure Vanilla JS + Fetch API + Chart.js (strictly persisted backend data).
 * Safe textContent DOM creation only — zero unsafe innerHTML.
 */

(function () {
    "use strict";

    const state = {
        materials: [],
        selectedMaterial: null,
        activeRoadmap: null,
        allTopics: [],
        activeTopic: null,
        activeAssessment: null,
        lastProgress: null,
        moduleChart: null,
        scoreChart: null,
    };

    function createEl(tag, className, text) {
        const el = document.createElement(tag);
        if (className) el.className = className;
        if (text !== undefined && text !== null) el.textContent = String(text);
        return el;
    }

    function showBanner(type, message) {
        const err = document.getElementById("leErrorBanner");
        const ok = document.getElementById("leSuccessBanner");
        if (err) { err.textContent = ""; err.classList.add("is-hidden"); }
        if (ok) { ok.textContent = ""; ok.classList.add("is-hidden"); }
        if (!message) return;
        const target = type === "error" ? err : ok;
        if (target) {
            target.textContent = message;
            target.classList.remove("is-hidden");
        }
        if (window.SkillForgeUI && typeof window.SkillForgeUI.showToast === "function") {
            window.SkillForgeUI.showToast(message, type);
        }
    }

    function setBtnLoading(btn, loading, loadingText, defaultText) {
        if (!btn) return;
        btn.disabled = loading;
        const label = btn.querySelector(".btn-label");
        const spinner = btn.querySelector(".btn-spinner");
        if (label) label.textContent = loading ? loadingText : defaultText;
        if (spinner) spinner.classList.toggle("is-hidden", !loading);
    }

    async function apiFetch(url, options) {
        const isForm = options && options.body instanceof FormData;
        const headers = isForm ? {} : { "Content-Type": "application/json" };
        const response = await fetch(url, {
            credentials: "same-origin",
            ...options,
            headers: { ...headers, ...(options && options.headers ? options.headers : {}) },
        });
        let data = {};
        try {
            data = await response.json();
        } catch (_err) {
            data = {};
        }
        return { ok: response.ok, status: response.status, data };
    }

    function formatBytes(bytes) {
        const n = Number(bytes) || 0;
        if (n < 1024) return `${n} B`;
        if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
        return `${(n / (1024 * 1024)).toFixed(2)} MB`;
    }

    function formatShortTime(iso) {
        if (!iso) return "";
        try {
            return new Date(iso).toLocaleString(undefined, {
                month: "short",
                day: "numeric",
                hour: "2-digit",
                minute: "2-digit",
            });
        } catch (_err) {
            return "";
        }
    }

    function badgeClass(status) {
        if (status === "completed") return "badge badge-success";
        if (status === "in_progress" || status === "processing") return "badge badge-amber";
        if (status === "failed") return "badge badge-danger";
        if (status === "uploaded") return "badge badge-info";
        return "badge";
    }

    function switchView(name) {
        if (window.SkillForgeUI && typeof window.SkillForgeUI.switchView === "function") {
            window.SkillForgeUI.switchView(name);
        }
    }

    /* ----------------------------------------------------------------------
       Overview & Real Persisted Analytics
       ---------------------------------------------------------------------- */
    function renderOverview(p) {
        const setText = function (id, value) {
            const el = document.getElementById(id);
            if (el) el.textContent = String(value);
        };

        setText("leStatDocs", p.total_documents ?? 0);
        setText("ovDocsMeta", `${p.processed_documents ?? 0} analyzed`);
        setText("leStatModules", p.total_modules ?? 0);
        setText("leStatTopics", `${p.completed_topics ?? 0} / ${p.total_topics ?? 0}`);
        setText("ovPendingFoot", `${p.pending_topics ?? 0} pending`);
        setText("leStatAvgScore", `${p.average_score ?? 0}%`);
        setText("ovAttemptsFoot", `${p.assessment_attempts ?? 0} attempts`);
        setText("leStatCompletion", `${p.overall_completion_percent ?? 0}%`);

        const bar = document.getElementById("leCompletionBar");
        if (bar) {
            bar.style.width = `${Math.max(0, Math.min(100, Number(p.overall_completion_percent) || 0))}%`;
        }

        // Spotlight / Recommended next action
        const action = p.recommended_next_action || {};
        setText("ovNextKicker", action.type === "study" ? "Continue Learning" : "Recommended Next Step");
        setText("ovNextTitle", action.title || "Get started with SkillForge AI");
        setText("ovNextDesc", action.description || "Upload a study PDF to create your personalized roadmap.");
        const nextBtn = document.getElementById("ovNextBtn");
        if (nextBtn) {
            nextBtn.textContent = action.cta || "Open Library";
            nextBtn.onclick = function () {
                if (action.topic_id) {
                    openTopicStudio(action.topic_id);
                    switchView("study");
                } else {
                    switchView(action.target_view || "materials");
                }
            };
        }

        // Module Progress Preview
        const modBox = document.getElementById("ovModuleProgress");
        if (modBox) {
            modBox.textContent = "";
            const mods = p.module_progress || [];
            if (!mods.length) {
                modBox.appendChild(createEl("p", "empty-note", "No learning modules yet. Analyze a PDF and generate a roadmap to see progress here."));
            } else {
                mods.slice(0, 6).forEach(function (mod) {
                    const row = createEl("div", "mod-progress-item");
                    const top = createEl("div", "mod-progress-top");
                    top.appendChild(createEl("strong", "", mod.title));
                    top.appendChild(createEl("span", "", `${mod.completed_topics}/${mod.total_topics} · ${mod.completion_percent}%`));
                    const track = createEl("div", "progress-track");
                    const fill = createEl("div", "progress-fill");
                    fill.style.width = `${Math.max(0, Math.min(100, mod.completion_percent || 0))}%`;
                    track.appendChild(fill);
                    row.appendChild(top);
                    row.appendChild(track);
                    modBox.appendChild(row);
                });
            }
        }

        // Recent Activity
        const actList = document.getElementById("ovActivityList");
        if (actList) {
            actList.textContent = "";
            const events = p.activity_history || [];
            if (!events.length) {
                actList.appendChild(createEl("p", "empty-note", "Your study activity will appear here as you upload notes and practice."));
            } else {
                events.slice(0, 7).forEach(function (ev) {
                    const row = createEl("div", "activity-row");
                    const markerClass =
                        ev.kind === "completed" ? "activity-marker is-success"
                        : ev.kind === "assessment" ? "activity-marker is-amber"
                        : ev.kind === "material" ? "activity-marker is-info"
                        : "activity-marker";
                    row.appendChild(createEl("span", markerClass));
                    const copy = createEl("div", "activity-copy");
                    copy.appendChild(createEl("strong", "", ev.title));
                    const stamp = formatShortTime(ev.timestamp);
                    copy.appendChild(createEl("span", "", stamp ? `${ev.detail} · ${stamp}` : ev.detail));
                    row.appendChild(copy);
                    actList.appendChild(row);
                });
            }
        }
    }

    function renderAnalyticsCharts(p) {
        // Module progress Chart.js bar chart
        const mods = p.module_progress || [];
        const modCanvas = document.getElementById("moduleProgressChart");
        const modWrap = document.getElementById("moduleChartWrap");
        const modEmpty = document.getElementById("moduleChartEmpty");
        if (modCanvas && modWrap && modEmpty) {
            if (!mods.length || typeof window.Chart !== "function") {
                modWrap.classList.add("is-hidden");
                modEmpty.classList.remove("is-hidden");
                if (!mods.length) modEmpty.textContent = "Generate a learning roadmap to see module-wise progress.";
            } else {
                modWrap.classList.remove("is-hidden");
                modEmpty.classList.add("is-hidden");
                if (state.moduleChart) state.moduleChart.destroy();
                state.moduleChart = new window.Chart(modCanvas, {
                    type: "bar",
                    data: {
                        labels: mods.map(function (m) {
                            return m.title.length > 26 ? `${m.title.slice(0, 26)}…` : m.title;
                        }),
                        datasets: [
                            {
                                label: "Completion %",
                                data: mods.map(function (m) { return m.completion_percent; }),
                                backgroundColor: "#0b6e66",
                                borderRadius: 4,
                                barThickness: 18,
                            },
                        ],
                    },
                    options: {
                        indexAxis: "y",
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: { legend: { display: false } },
                        scales: {
                            x: { beginAtZero: true, max: 100, grid: { color: "#e4e1d8" } },
                            y: { grid: { display: false } },
                        },
                    },
                });
            }
        }

        // Assessment score history Chart.js line chart
        const scores = p.score_history || [];
        const scoreCanvas = document.getElementById("scoreHistoryChart");
        const scoreWrap = document.getElementById("scoreChartWrap");
        const scoreEmpty = document.getElementById("scoreChartEmpty");
        if (scoreCanvas && scoreWrap && scoreEmpty) {
            if (!scores.length || typeof window.Chart !== "function") {
                scoreWrap.classList.add("is-hidden");
                scoreEmpty.classList.remove("is-hidden");
                if (!scores.length) scoreEmpty.textContent = "Submit practice answers to populate your score trend.";
            } else {
                scoreWrap.classList.remove("is-hidden");
                scoreEmpty.classList.add("is-hidden");
                if (state.scoreChart) state.scoreChart.destroy();
                state.scoreChart = new window.Chart(scoreCanvas, {
                    type: "line",
                    data: {
                        labels: scores.map(function (_s, i) { return `#${i + 1}`; }),
                        datasets: [
                            {
                                label: "Overall Score",
                                data: scores.map(function (s) { return s.overall_score; }),
                                borderColor: "#0b6e66",
                                backgroundColor: "rgba(11, 110, 102, 0.12)",
                                fill: true,
                                tension: 0.25,
                                pointRadius: 4,
                                pointBackgroundColor: "#0b6e66",
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: { legend: { display: false } },
                        scales: {
                            y: { beginAtZero: true, max: 100, grid: { color: "#e4e1d8" } },
                            x: { grid: { display: false } },
                        },
                    },
                });
            }
        }

        // Strong & weak areas
        const renderInsight = function (id, items, badgeCls, emptyText) {
            const box = document.getElementById(id);
            if (!box) return;
            box.textContent = "";
            if (!items || !items.length) {
                box.appendChild(createEl("p", "empty-note", emptyText));
                return;
            }
            items.forEach(function (item) {
                const row = createEl("div", "insight-row");
                const left = createEl("div");
                left.appendChild(createEl("strong", "", item.title));
                const meta = createEl("div", "material-meta", `${item.attempts} attempt${item.attempts === 1 ? "" : "s"}`);
                left.appendChild(meta);
                row.appendChild(left);
                row.appendChild(createEl("span", badgeCls, `${item.avg_score}%`));
                box.appendChild(row);
            });
        };
        renderInsight("anStrongAreas", p.strong_areas, "badge badge-success", "No topics averaging 75%+ yet.");
        renderInsight("anWeakAreas", p.weak_areas, "badge badge-amber", "No topics flagged below 75%.");

        // Assessment History table
        const tbody = document.getElementById("anHistoryBody");
        if (tbody) {
            tbody.textContent = "";
            const rows = p.recent_results || [];
            if (!rows.length) {
                const tr = createEl("tr");
                const td = createEl("td", "empty-note", "No assessment attempts recorded yet.");
                td.colSpan = 5;
                tr.appendChild(td);
                tbody.appendChild(tr);
            } else {
                rows.forEach(function (r) {
                    const tr = createEl("tr");
                    tr.appendChild(createEl("td", "cell-primary", (r.question_text || "").slice(0, 72)));
                    tr.appendChild(createEl("td", "", r.language || "en-IN"));
                    tr.appendChild(createEl("td", "tabular", `${r.correctness_score}`));
                    tr.appendChild(createEl("td", "tabular", `${r.concept_coverage_score}`));
                    const scTd = createEl("td");
                    const cls = r.overall_score >= 75 ? "badge badge-success" : r.overall_score >= 50 ? "badge badge-amber" : "badge badge-danger";
                    scTd.appendChild(createEl("span", cls, `${r.overall_score}/100`));
                    tr.appendChild(scTd);
                    tbody.appendChild(tr);
                });
            }
        }
    }

    async function loadProgress() {
        const result = await apiFetch("/api/progress", { method: "GET" });
        if (result.status === 401) {
            window.location.href = "/login";
            return;
        }
        if (!result.ok || !result.data.progress) return;
        state.lastProgress = result.data.progress;
        renderOverview(state.lastProgress);
        renderAnalyticsCharts(state.lastProgress);
        await syncTopicNavigator(state.lastProgress.roadmaps || []);
    }

    async function syncTopicNavigator(roadmaps) {
        const picker = document.getElementById("studyTopicPicker");
        if (!picker) return;
        const collected = [];
        for (let i = 0; i < roadmaps.length; i += 1) {
            const rmResp = await apiFetch(`/api/roadmaps/${roadmaps[i].id}`, { method: "GET" });
            if (!rmResp.ok || !rmResp.data.roadmap) continue;
            (rmResp.data.roadmap.modules || []).forEach(function (mod) {
                (mod.topics || []).forEach(function (t) {
                    collected.push({ id: t.id, title: t.title, moduleTitle: mod.title, status: t.status });
                });
            });
        }
        state.allTopics = collected;
        const currentId = state.activeTopic ? state.activeTopic.id : null;
        picker.textContent = "";
        const ph = createEl(
            "option",
            "",
            collected.length ? "Choose a topic..." : "No topics yet — build a roadmap"
        );
        ph.value = "";
        picker.appendChild(ph);
        collected.forEach(function (t) {
            const opt = createEl("option", "", `${t.moduleTitle} — ${t.title}`);
            opt.value = String(t.id);
            if (currentId && t.id === currentId) opt.selected = true;
            picker.appendChild(opt);
        });
        updatePrevNextButtons();
    }

    function updatePrevNextButtons() {
        const prevBtn = document.getElementById("studyPrevBtn");
        const nextBtn = document.getElementById("studyNextBtn");
        if (!prevBtn || !nextBtn) return;
        const idx = state.activeTopic
            ? state.allTopics.findIndex(function (t) { return t.id === state.activeTopic.id; })
            : -1;
        prevBtn.disabled = idx <= 0;
        nextBtn.disabled = idx === -1 || idx >= state.allTopics.length - 1;
    }

    /* ----------------------------------------------------------------------
       Materials & Roadmaps
       ---------------------------------------------------------------------- */
    function renderMaterialsList() {
        const container = document.getElementById("leMaterialsList");
        if (!container) return;
        container.textContent = "";
        if (!state.materials.length) {
            container.appendChild(createEl("p", "empty-note", "No PDFs uploaded yet."));
            return;
        }
        state.materials.forEach(function (mat) {
            const isSelected = state.selectedMaterial && state.selectedMaterial.id === mat.id;
            const item = createEl("article", isSelected ? "material-item is-selected" : "material-item");

            const top = createEl("div", "material-item-top");
            const info = createEl("div");
            info.appendChild(createEl("div", "material-title", mat.title));
            info.appendChild(
                createEl(
                    "div",
                    "material-meta",
                    `${mat.original_filename} · ${mat.page_count} pages · ${formatBytes(mat.file_size)}`
                )
            );
            top.appendChild(info);
            top.appendChild(createEl("span", badgeClass(mat.processing_status), mat.processing_status));
            item.appendChild(top);

            if (mat.ocr_required) {
                item.appendChild(createEl("span", "field-error", "Scanned PDF — OCR required before analysis."));
            }

            const actions = createEl("div", "material-actions");
            const openBtn = createEl("button", isSelected ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm", isSelected ? "Selected" : "Open");
            openBtn.type = "button";
            openBtn.addEventListener("click", function () { selectMaterial(mat.id); });

            const delBtn = createEl("button", "btn btn-danger-ghost btn-sm", "Delete");
            delBtn.type = "button";
            delBtn.addEventListener("click", function () { deleteMaterial(mat.id, mat.title); });

            actions.appendChild(openBtn);
            actions.appendChild(delBtn);
            item.appendChild(actions);
            container.appendChild(item);
        });
    }

    async function loadMaterials() {
        const result = await apiFetch("/api/materials", { method: "GET" });
        if (result.status === 401) {
            window.location.href = "/login";
            return;
        }
        if (!result.ok) {
            showBanner("error", result.data.message || "Could not load materials.");
            return;
        }
        state.materials = result.data.materials || [];
        renderMaterialsList();
    }

    async function deleteMaterial(id, title) {
        if (!window.confirm(`Delete "${title}" and its saved roadmaps?`)) return;
        const result = await apiFetch(`/api/materials/${id}`, { method: "DELETE" });
        if (!result.ok) {
            showBanner("error", result.data.message || "Could not delete material.");
            return;
        }
        showBanner("success", "Study material deleted.");
        if (state.selectedMaterial && state.selectedMaterial.id === id) {
            state.selectedMaterial = null;
            state.activeRoadmap = null;
            state.activeTopic = null;
            document.getElementById("leNoSelection").classList.remove("is-hidden");
            document.getElementById("leSelectedView").classList.add("is-hidden");
            document.getElementById("leStudyStudio").classList.add("is-hidden");
            document.getElementById("leStudyEmpty").classList.remove("is-hidden");
        }
        await Promise.all([loadMaterials(), loadProgress()]);
    }

    function renderStructure(structure) {
        const box = document.getElementById("leStructureBox");
        const list = document.getElementById("leChaptersList");
        const genBox = document.getElementById("leRoadmapGenBox");
        if (!box || !list || !genBox) return;
        list.textContent = "";
        if (!structure || !structure.chapters || !structure.chapters.length) {
            box.classList.add("is-hidden");
            genBox.classList.add("is-hidden");
            return;
        }
        structure.chapters.forEach(function (ch) {
            const card = createEl("div", "chapter-card");
            card.appendChild(createEl("strong", "", `Chapter ${ch.order_index}: ${ch.title}`));
            if (ch.summary) card.appendChild(createEl("p", "material-meta", ch.summary));
            if (ch.topics && ch.topics.length) {
                const chips = createEl("div", "chip-row");
                ch.topics.forEach(function (t) {
                    chips.appendChild(createEl("span", "tag tag-brand", `${t.title} · ${t.difficulty}`));
                });
                card.appendChild(chips);
            }
            list.appendChild(card);
        });
        box.classList.remove("is-hidden");
        genBox.classList.remove("is-hidden");
    }

    function renderRoadmap(roadmap) {
        const wrap = document.getElementById("leRoadmapView");
        const titleEl = document.getElementById("leRoadmapTitle");
        const summaryEl = document.getElementById("leRoadmapSummary");
        const list = document.getElementById("leModulesList");
        if (!wrap || !list) return;
        list.textContent = "";
        if (!roadmap || !roadmap.modules || !roadmap.modules.length) {
            wrap.classList.add("is-hidden");
            return;
        }
        if (titleEl) titleEl.textContent = roadmap.title;
        if (summaryEl) {
            const subjectPrefix = roadmap.subject ? `${roadmap.subject} · ` : "";
            summaryEl.textContent = `${subjectPrefix}${roadmap.summary || `${roadmap.learning_goal} · ${roadmap.available_time}`}`;
        }
        roadmap.modules.forEach(function (mod) {
            const card = createEl("article", "module-card");
            const head = createEl("div", "module-head");
            const headInfo = createEl("div");
            headInfo.appendChild(createEl("strong", "", `Module ${mod.order_index}: ${mod.title}`));
            headInfo.appendChild(
                createEl(
                    "span",
                    "material-meta",
                    `${mod.difficulty} · ${mod.estimated_minutes} min · ${mod.completed_topics}/${mod.topic_count} completed`
                )
            );
            head.appendChild(headInfo);
            card.appendChild(head);

            const tWrap = createEl("div", "module-topics");
            (mod.topics || []).forEach(function (topic) {
                const btn = createEl("button", "topic-row-btn");
                btn.type = "button";
                btn.appendChild(createEl("span", "topic-row-title", topic.title));
                btn.appendChild(createEl("span", badgeClass(topic.status), topic.status.replace("_", " ")));
                btn.addEventListener("click", function () {
                    openTopicStudio(topic.id);
                    switchView("study");
                });
                tWrap.appendChild(btn);
            });
            card.appendChild(tWrap);
            list.appendChild(card);
        });
        wrap.classList.remove("is-hidden");
    }

    async function selectMaterial(materialId, preserveBanner) {
        if (!preserveBanner) showBanner("", "");
        const result = await apiFetch(`/api/materials/${materialId}`, { method: "GET" });
        if (!result.ok || !result.data.material) {
            showBanner("error", result.data.message || "Could not open study material.");
            return;
        }
        const mat = result.data.material;
        state.selectedMaterial = mat;
        renderMaterialsList();

        document.getElementById("leNoSelection").classList.add("is-hidden");
        document.getElementById("leSelectedView").classList.remove("is-hidden");
        document.getElementById("leSelectedTitle").textContent = mat.title;
        document.getElementById("leSelectedMeta").textContent =
            `${mat.original_filename} · ${mat.page_count} pages · ${mat.char_count} chars · Subject: ${mat.subject || "Pending analysis"}`;

        const statusChip = document.getElementById("leSelectedStatus");
        statusChip.className = badgeClass(mat.processing_status);
        statusChip.textContent = mat.processing_status;

        const ocrNotice = document.getElementById("leOcrNotice");
        const processBtn = document.getElementById("leProcessBtn");
        if (mat.ocr_required) {
            ocrNotice.textContent = mat.processing_error || "OCR is required for this scanned PDF.";
            ocrNotice.classList.remove("is-hidden");
            processBtn.disabled = true;
        } else {
            ocrNotice.textContent = "";
            ocrNotice.classList.add("is-hidden");
            processBtn.disabled = false;
        }

        renderStructure(mat.structure);

        const rmResp = await apiFetch(`/api/materials/${materialId}/roadmap`, { method: "GET" });
        if (rmResp.ok && rmResp.data.roadmap) {
            state.activeRoadmap = rmResp.data.roadmap;
            renderRoadmap(state.activeRoadmap);
        } else {
            state.activeRoadmap = null;
            renderRoadmap(null);
        }
    }

    /* ----------------------------------------------------------------------
       Study & Practice Studio
       ---------------------------------------------------------------------- */
    function renderEvaluationResult(container, result) {
        const scoreGrid = createEl("div", "score-strip");
        [
            { label: "Overall", value: `${result.overall_score}/100`, overall: true },
            { label: "Correctness", value: `${result.correctness_score}` },
            { label: "Coverage", value: `${result.concept_coverage_score}` },
            { label: "Accuracy", value: `${result.technical_accuracy_score}` },
            { label: "Clarity", value: `${result.clarity_score}` },
        ].forEach(function (entry) {
            const tile = createEl("div", entry.overall ? "score-tile is-overall" : "score-tile");
            tile.appendChild(createEl("strong", "", entry.value));
            tile.appendChild(createEl("span", "", entry.label));
            scoreGrid.appendChild(tile);
        });
        container.appendChild(scoreGrid);

        [
            ["Concept Coverage", result.concept_coverage],
            ["Technical Accuracy", result.technical_accuracy],
            ["Clarity", result.clarity],
        ].forEach(function (pair) {
            if (!pair[1]) return;
            const b = createEl("div", "reading-block");
            b.appendChild(createEl("h4", "", pair[0]));
            b.appendChild(createEl("p", "", pair[1]));
            container.appendChild(b);
        });

        if (result.missing_concepts && result.missing_concepts.length) {
            const b = createEl("div", "reading-block");
            b.appendChild(createEl("h4", "", "Missing Concepts"));
            const chips = createEl("div", "chip-row");
            result.missing_concepts.forEach(function (c) { chips.appendChild(createEl("span", "tag", c)); });
            b.appendChild(chips);
            container.appendChild(b);
        }
        if (result.improvement_suggestions && result.improvement_suggestions.length) {
            const b = createEl("div", "reading-block");
            b.appendChild(createEl("h4", "", "Improvement Suggestions"));
            const ul = createEl("ul", "bullet-list");
            result.improvement_suggestions.forEach(function (s) { ul.appendChild(createEl("li", "", s)); });
            b.appendChild(ul);
            container.appendChild(b);
        }
        if (result.feedback_text) {
            const b = createEl("div", "reading-block");
            b.appendChild(createEl("h4", "", "Coaching Feedback"));
            b.appendChild(createEl("p", "", result.feedback_text));
            container.appendChild(b);
        }
    }

    function renderPracticeAssessment(assessment) {
        const list = document.getElementById("lePracticeList");
        if (!list) return;
        list.textContent = "";
        if (!assessment || !assessment.questions || !assessment.questions.length) {
            list.appendChild(createEl("p", "empty-note", "Generate practice questions to test your understanding."));
            return;
        }
        assessment.questions.forEach(function (q, idx) {
            const box = createEl("div", "question-box");
            box.appendChild(createEl("h5", "", `Q${idx + 1}. ${q.question}`));
            if (q.expected_concepts && q.expected_concepts.length) {
                const chips = createEl("div", "chip-row");
                q.expected_concepts.forEach(function (c) { chips.appendChild(createEl("span", "tag tag-brand", c)); });
                box.appendChild(chips);
            }

            const textarea = createEl("textarea", "form-input form-textarea");
            textarea.rows = 2;
            textarea.placeholder = "Type your answer (English or Telugu-English code-mix accepted)...";

            const submitBtn = createEl("button", "btn btn-primary btn-sm", "Submit Answer");
            submitBtn.type = "button";
            const evalOut = createEl("div", "reading-output is-hidden");

            submitBtn.addEventListener("click", async function () {
                const answer = textarea.value.trim();
                if (!answer) {
                    showBanner("error", "Please enter your answer before submitting.");
                    return;
                }
                submitBtn.disabled = true;
                submitBtn.textContent = "Evaluating...";
                evalOut.textContent = "";
                evalOut.classList.add("is-hidden");
                try {
                    const lang = document.getElementById("leStudyLang").value;
                    const resp = await apiFetch(`/api/learning/topics/${state.activeTopic.id}/evaluate`, {
                        method: "POST",
                        body: JSON.stringify({
                            assessment_id: assessment.id,
                            question_index: idx,
                            student_answer: answer,
                            language: lang,
                            include_feedback: true,
                        }),
                    });
                    if (!resp.ok) {
                        showBanner("error", resp.data.message || "Could not evaluate answer.");
                        return;
                    }
                    renderEvaluationResult(evalOut, resp.data.result);
                    evalOut.classList.remove("is-hidden");
                    showBanner("success", `Answer evaluated: ${resp.data.result.overall_score}/100.`);
                    await Promise.all([loadProgress(), openTopicStudio(state.activeTopic.id, true)]);
                } finally {
                    submitBtn.disabled = false;
                    submitBtn.textContent = "Submit Answer";
                }
            });

            box.appendChild(textarea);
            box.appendChild(submitBtn);
            box.appendChild(evalOut);
            list.appendChild(box);
        });
    }

    async function openTopicStudio(topicId, preserveOutputs) {
        const result = await apiFetch(`/api/learning/topics/${topicId}`, { method: "GET" });
        if (!result.ok || !result.data.topic) {
            showBanner("error", result.data.message || "Could not load topic details.");
            return;
        }
        const topic = result.data.topic;
        state.activeTopic = topic;

        document.getElementById("leStudyEmpty").classList.add("is-hidden");
        document.getElementById("leStudyStudio").classList.remove("is-hidden");
        document.getElementById("leStudyModuleLabel").textContent = topic.module_title || "Module";
        document.getElementById("leStudyTopicTitle").textContent = topic.title;
        document.getElementById("leStudyTopicDesc").textContent = topic.description || "";

        const chipsBox = document.getElementById("leStudyConceptChips");
        if (chipsBox) {
            chipsBox.textContent = "";
            (topic.key_concepts || []).forEach(function (c) {
                chipsBox.appendChild(createEl("span", "tag tag-brand", c));
            });
        }

        const chip = document.getElementById("leStudyStatusChip");
        chip.className = badgeClass(topic.status);
        chip.textContent = topic.status.replace("_", " ");

        const picker = document.getElementById("studyTopicPicker");
        if (picker) picker.value = String(topic.id);
        updatePrevNextButtons();

        if (!preserveOutputs) {
            document.getElementById("leSourceNote").classList.add("is-hidden");
            const expOut = document.getElementById("leStudyExplainOutput");
            expOut.textContent = "";
            expOut.classList.add("is-hidden");
            const listenBtn = document.getElementById("leListenExplanationBtn");
            if (listenBtn) listenBtn.classList.add("is-hidden");
            if (topic.assessments && topic.assessments.length) {
                state.activeAssessment = topic.assessments[0];
                renderPracticeAssessment(state.activeAssessment);
            } else {
                state.activeAssessment = null;
                renderPracticeAssessment(null);
            }
        }

        // Past attempts
        const pastBox = document.getElementById("lePastResultsBox");
        const pastList = document.getElementById("lePastResultsList");
        pastList.textContent = "";
        const allResults = [];
        (topic.assessments || []).forEach(function (a) {
            (a.results || []).forEach(function (r) { allResults.push(r); });
        });
        if (allResults.length) {
            allResults.slice(0, 6).forEach(function (r) {
                const row = createEl("div", "question-box");
                row.appendChild(createEl("strong", "", `${r.overall_score}/100 — ${r.question_text}`));
                row.appendChild(createEl("p", "material-meta", `Your answer: ${r.student_answer}`));
                if (r.feedback_text) row.appendChild(createEl("p", "material-meta", `Feedback: ${r.feedback_text}`));
                pastList.appendChild(row);
            });
            pastBox.classList.remove("is-hidden");
        } else {
            pastBox.classList.add("is-hidden");
        }
    }

    /* ----------------------------------------------------------------------
       Event Wiring
       ---------------------------------------------------------------------- */
    function initEvents() {
        const globalRefresh = document.getElementById("globalRefreshBtn");
        if (globalRefresh) {
            globalRefresh.addEventListener("click", function () {
                loadMaterials();
                loadProgress();
            });
        }

        const picker = document.getElementById("studyTopicPicker");
        if (picker) {
            picker.addEventListener("change", function () {
                if (picker.value) openTopicStudio(Number.parseInt(picker.value, 10));
            });
        }
        const prevBtn = document.getElementById("studyPrevBtn");
        const nextBtn = document.getElementById("studyNextBtn");
        if (prevBtn) {
            prevBtn.addEventListener("click", function () {
                const idx = state.allTopics.findIndex(function (t) { return state.activeTopic && t.id === state.activeTopic.id; });
                if (idx > 0) openTopicStudio(state.allTopics[idx - 1].id);
            });
        }
        if (nextBtn) {
            nextBtn.addEventListener("click", function () {
                const idx = state.allTopics.findIndex(function (t) { return state.activeTopic && t.id === state.activeTopic.id; });
                if (idx >= 0 && idx < state.allTopics.length - 1) openTopicStudio(state.allTopics[idx + 1].id);
            });
        }

        const uploadForm = document.getElementById("leUploadForm");
        const uploadBtn = document.getElementById("leUploadBtn");
        if (uploadForm) {
            uploadForm.addEventListener("submit", async function (ev) {
                ev.preventDefault();
                showBanner("", "");
                const fileInput = document.getElementById("lePdfFile");
                if (!fileInput.files || !fileInput.files.length) {
                    showBanner("error", "Please choose a PDF file to upload.");
                    return;
                }
                const formData = new FormData();
                formData.append("file", fileInput.files[0]);
                const titleVal = document.getElementById("lePdfTitle").value.trim();
                if (titleVal) formData.append("title", titleVal);
                formData.append("language", document.getElementById("lePdfLang").value);

                setBtnLoading(uploadBtn, true, "Uploading...", "Upload PDF");
                try {
                    const result = await apiFetch("/api/materials/upload", { method: "POST", body: formData });
                    if (!result.ok) {
                        showBanner("error", result.data.message || "PDF upload failed.");
                        return;
                    }
                    uploadForm.reset();
                    showBanner("success", result.data.message || "PDF uploaded.");
                    await Promise.all([loadMaterials(), loadProgress()]);
                    if (result.data.material && result.data.material.id) {
                        await selectMaterial(result.data.material.id, true);
                    }
                } finally {
                    setBtnLoading(uploadBtn, false, "Uploading...", "Upload PDF");
                }
            });
        }

        const refreshBtn = document.getElementById("leRefreshBtn");
        if (refreshBtn) {
            refreshBtn.addEventListener("click", function () {
                loadMaterials();
                loadProgress();
            });
        }

        const processBtn = document.getElementById("leProcessBtn");
        if (processBtn) {
            processBtn.addEventListener("click", async function () {
                if (!state.selectedMaterial) return;
                showBanner("", "");
                setBtnLoading(processBtn, true, "Analyzing PDF...", "Analyze PDF (Sarvam 105B)");
                try {
                    const result = await apiFetch(`/api/materials/${state.selectedMaterial.id}/process`, { method: "POST" });
                    if (!result.ok) {
                        showBanner("error", result.data.message || "Could not analyze PDF.");
                        await selectMaterial(state.selectedMaterial.id, true);
                        return;
                    }
                    showBanner("success", "Document analyzed! Chapters and topics are ready.");
                    await Promise.all([loadMaterials(), loadProgress(), selectMaterial(state.selectedMaterial.id, true)]);
                } finally {
                    setBtnLoading(processBtn, false, "Analyzing PDF...", "Analyze PDF (Sarvam 105B)");
                }
            });
        }

        const roadmapForm = document.getElementById("leRoadmapForm");
        const roadmapBtn = document.getElementById("leRoadmapBtn");
        if (roadmapForm) {
            roadmapForm.addEventListener("submit", async function (ev) {
                ev.preventDefault();
                if (!state.selectedMaterial) return;
                showBanner("", "");
                const goal = document.getElementById("leGoal").value.trim();
                const time = document.getElementById("leTime").value.trim();
                const level = document.getElementById("leLevel").value;
                if (!goal || !time) {
                    showBanner("error", "Please enter your learning goal and available study time.");
                    return;
                }
                setBtnLoading(roadmapBtn, true, "Building roadmap...", "Generate Roadmap");
                try {
                    const result = await apiFetch(`/api/materials/${state.selectedMaterial.id}/roadmap`, {
                        method: "POST",
                        body: JSON.stringify({ learning_goal: goal, available_time: time, current_knowledge: level }),
                    });
                    if (!result.ok) {
                        showBanner("error", result.data.message || "Could not generate roadmap.");
                        return;
                    }
                    state.activeRoadmap = result.data.roadmap;
                    renderRoadmap(state.activeRoadmap);
                    showBanner("success", "Personalized learning roadmap saved!");
                    await Promise.all([loadMaterials(), loadProgress()]);
                } finally {
                    setBtnLoading(roadmapBtn, false, "Building roadmap...", "Generate Roadmap");
                }
            });
        }

        const explainBtn = document.getElementById("leExplainTopicBtn");
        if (explainBtn) {
            explainBtn.addEventListener("click", async function () {
                if (!state.activeTopic) return;
                showBanner("", "");
                const out = document.getElementById("leStudyExplainOutput");
                const note = document.getElementById("leSourceNote");
                out.textContent = "";
                out.classList.add("is-hidden");
                setBtnLoading(explainBtn, true, "Explaining...", "Generate Explanation");
                try {
                    const result = await apiFetch("/api/learning/explain", {
                        method: "POST",
                        body: JSON.stringify({
                            topic_id: state.activeTopic.id,
                            language: document.getElementById("leStudyLang").value,
                        }),
                    });
                    if (!result.ok) {
                        showBanner("error", result.data.message || "Could not generate explanation.");
                        return;
                    }
                    const exp = result.data.explanation;
                    note.textContent = exp.source_note || "";
                    note.classList.toggle("is-warning", !exp.has_sufficient_source);
                    note.classList.remove("is-hidden");

                    [
                        ["Simple Explanation", exp.simple_explanation],
                        ["Technical Explanation", exp.technical_explanation],
                        ["Practical Example", exp.practical_example],
                    ].forEach(function (pair) {
                        const b = createEl("div", "reading-block");
                        b.appendChild(createEl("h4", "", pair[0]));
                        b.appendChild(createEl("p", "", pair[1] || ""));
                        out.appendChild(b);
                    });
                    const cBlock = createEl("div", "reading-block");
                    cBlock.appendChild(createEl("h4", "", "Important Concepts"));
                    const chips = createEl("div", "chip-row");
                    (exp.important_concepts || []).forEach(function (c) { chips.appendChild(createEl("span", "tag tag-brand", c)); });
                    cBlock.appendChild(chips);
                    out.appendChild(cBlock);
                    const rBlock = createEl("div", "reading-block");
                    rBlock.appendChild(createEl("h4", "", "Short Recap"));
                    rBlock.appendChild(createEl("p", "", exp.short_recap || ""));
                    out.appendChild(rBlock);

                    out.classList.remove("is-hidden");
                    document.dispatchEvent(
                        new CustomEvent("skillforge:explanation-ready", {
                            detail: { explanation: exp, language: document.getElementById("leStudyLang").value },
                        })
                    );
                    await loadProgress();
                } finally {
                    setBtnLoading(explainBtn, false, "Explaining...", "Generate Explanation");
                }
            });
        }

        const qForm = document.getElementById("leTopicQuestionsForm");
        const qBtn = document.getElementById("leGenQuestionsBtn");
        if (qForm) {
            qForm.addEventListener("submit", async function (ev) {
                ev.preventDefault();
                if (!state.activeTopic) return;
                showBanner("", "");
                setBtnLoading(qBtn, true, "Generating...", "Generate Questions");
                try {
                    const count = Number.parseInt(document.getElementById("lePracticeCount").value, 10) || 2;
                    const diff = document.getElementById("lePracticeDiff").value;
                    const result = await apiFetch(`/api/learning/topics/${state.activeTopic.id}/questions`, {
                        method: "POST",
                        body: JSON.stringify({ difficulty: diff, count }),
                    });
                    if (!result.ok) {
                        showBanner("error", result.data.message || "Could not generate questions.");
                        return;
                    }
                    state.activeAssessment = result.data.assessment;
                    renderPracticeAssessment(state.activeAssessment);
                    showBanner("success", "Practice questions generated and saved.");
                    await loadProgress();
                } finally {
                    setBtnLoading(qBtn, false, "Generating...", "Generate Questions");
                }
            });
        }

        const completeBtn = document.getElementById("leCompleteTopicBtn");
        if (completeBtn) {
            completeBtn.addEventListener("click", async function () {
                if (!state.activeTopic) return;
                showBanner("", "");
                completeBtn.disabled = true;
                try {
                    const result = await apiFetch(`/api/learning/topics/${state.activeTopic.id}/complete`, { method: "POST" });
                    if (!result.ok) {
                        showBanner("error", result.data.message || "Could not mark topic complete.");
                        return;
                    }
                    showBanner("success", "Topic marked as completed!");
                    await Promise.all([
                        openTopicStudio(state.activeTopic.id, true),
                        loadProgress(),
                        state.selectedMaterial ? selectMaterial(state.selectedMaterial.id, true) : Promise.resolve(),
                    ]);
                } finally {
                    completeBtn.disabled = false;
                }
            });
        }

        document.addEventListener("skillforge:view-changed", function (ev) {
            if (ev.detail && ev.detail.view === "analytics" && state.lastProgress) {
                renderAnalyticsCharts(state.lastProgress);
            }
        });
    }

    document.addEventListener("DOMContentLoaded", function () {
        if (!document.getElementById("learning-engine")) return;
        initEvents();
        loadMaterials();
        loadProgress();
    });
})();
