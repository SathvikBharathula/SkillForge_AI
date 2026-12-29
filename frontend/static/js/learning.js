/**
 * SkillForge AI — Phase 3 Learning Engine Client
 * Vanilla JavaScript using Fetch API and safe textContent DOM rendering only.
 */

(function () {
    "use strict";

    const state = {
        materials: [],
        selectedMaterial: null,
        activeRoadmap: null,
        activeTopic: null,
        activeAssessment: null,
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
        if (err) {
            err.textContent = "";
            err.classList.add("is-hidden");
        }
        if (ok) {
            ok.textContent = "";
            ok.classList.add("is-hidden");
        }
        if (!message) return;
        const target = type === "error" ? err : ok;
        if (target) {
            target.textContent = message;
            target.classList.remove("is-hidden");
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
        const headers = options && options.body instanceof FormData
            ? {}
            : { "Content-Type": "application/json" };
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
        const num = Number(bytes) || 0;
        if (num < 1024) return `${num} B`;
        if (num < 1024 * 1024) return `${(num / 1024).toFixed(1)} KB`;
        return `${(num / (1024 * 1024)).toFixed(2)} MB`;
    }

    function statusChipClass(status) {
        if (status === "completed") return "status-chip";
        if (status === "processing" || status === "in_progress") return "status-chip status-chip-blue";
        if (status === "failed") return "status-chip";
        return "status-chip status-chip-muted";
    }

    /* ----------------------------------------------------------------------
       Progress Strip
       ---------------------------------------------------------------------- */
    async function loadProgress() {
        const result = await apiFetch("/api/progress", { method: "GET" });
        if (!result.ok || !result.data.progress) return;
        const p = result.data.progress;

        const docsEl = document.getElementById("leStatDocs");
        const modsEl = document.getElementById("leStatModules");
        const topicsEl = document.getElementById("leStatTopics");
        const avgEl = document.getElementById("leStatAvgScore");
        const compEl = document.getElementById("leStatCompletion");
        const barEl = document.getElementById("leCompletionBar");

        if (docsEl) docsEl.textContent = String(p.total_documents ?? 0);
        if (modsEl) modsEl.textContent = String(p.total_modules ?? 0);
        if (topicsEl) topicsEl.textContent = `${p.completed_topics ?? 0} / ${p.total_topics ?? 0}`;
        if (avgEl) avgEl.textContent = `${p.average_score ?? 0}%`;
        if (compEl) compEl.textContent = `${p.overall_completion_percent ?? 0}%`;
        if (barEl) barEl.style.width = `${Math.max(0, Math.min(100, Number(p.overall_completion_percent) || 0))}%`;
    }

    /* ----------------------------------------------------------------------
       Materials List & Upload
       ---------------------------------------------------------------------- */
    function renderMaterialsList() {
        const container = document.getElementById("leMaterialsList");
        if (!container) return;
        container.textContent = "";

        if (!state.materials.length) {
            container.appendChild(
                createEl("p", "empty-note", "No PDFs uploaded yet. Upload your first study material above.")
            );
            return;
        }

        state.materials.forEach(function (mat) {
            const isSelected = state.selectedMaterial && state.selectedMaterial.id === mat.id;
            const item = createEl("article", isSelected ? "le-material-item is-selected" : "le-material-item");

            const top = createEl("div", "le-material-top");
            const info = createEl("div");
            info.appendChild(createEl("div", "le-material-title", mat.title));
            info.appendChild(
                createEl(
                    "div",
                    "le-material-meta",
                    `${mat.original_filename} · ${mat.page_count} pages · ${formatBytes(mat.file_size)}`
                )
            );
            top.appendChild(info);
            top.appendChild(createEl("span", statusChipClass(mat.processing_status), mat.processing_status));
            item.appendChild(top);

            if (mat.ocr_required) {
                item.appendChild(createEl("span", "field-error", "Scanned PDF detected — OCR required."));
            }

            const actions = createEl("div", "le-material-actions");
            const openBtn = createEl("button", "btn btn-secondary btn-sm", isSelected ? "Opened" : "Open");
            openBtn.type = "button";
            openBtn.addEventListener("click", function () {
                selectMaterial(mat.id);
            });

            const delBtn = createEl("button", "btn btn-danger-ghost btn-sm", "Delete");
            delBtn.type = "button";
            delBtn.addEventListener("click", function () {
                deleteMaterial(mat.id, mat.title);
            });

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
        }
        await Promise.all([loadMaterials(), loadProgress()]);
    }

    /* ----------------------------------------------------------------------
       Selected Material, Structure & Roadmap
       ---------------------------------------------------------------------- */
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
            const card = createEl("div", "le-chapter-card");
            card.appendChild(createEl("strong", "", `Chapter ${ch.order_index}: ${ch.title}`));
            if (ch.summary) {
                card.appendChild(createEl("p", "le-material-meta", ch.summary));
            }
            if (ch.topics && ch.topics.length) {
                const chips = createEl("div", "ai-chip-list");
                ch.topics.forEach(function (t) {
                    chips.appendChild(createEl("span", "tag tag-teal", `${t.title} (${t.difficulty})`));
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
            const card = createEl("article", "le-module-card");
            const head = createEl("div", "le-module-head");
            const headInfo = createEl("div");
            headInfo.appendChild(createEl("strong", "", `Module ${mod.order_index}: ${mod.title}`));
            headInfo.appendChild(
                createEl(
                    "div",
                    "le-material-meta",
                    `${mod.difficulty} · ${mod.estimated_minutes} min · ${mod.completed_topics}/${mod.topic_count} topics done`
                )
            );
            head.appendChild(headInfo);
            card.appendChild(head);

            if (mod.description) {
                card.appendChild(createEl("p", "le-material-meta", mod.description));
            }

            (mod.topics || []).forEach(function (topic) {
                const row = createEl("div", "le-topic-row");
                row.setAttribute("role", "button");
                row.tabIndex = 0;
                row.appendChild(createEl("span", "le-topic-row-title", topic.title));
                row.appendChild(
                    createEl("span", statusChipClass(topic.status), topic.status.replace("_", " "))
                );
                row.addEventListener("click", function () {
                    openTopicStudio(topic.id);
                });
                row.addEventListener("keydown", function (ev) {
                    if (ev.key === "Enter" || ev.key === " ") {
                        ev.preventDefault();
                        openTopicStudio(topic.id);
                    }
                });
                card.appendChild(row);
            });

            list.appendChild(card);
        });

        wrap.classList.remove("is-hidden");
    }

    async function selectMaterial(materialId, preserveBanner) {
        if (!preserveBanner) {
            showBanner("", "");
        }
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
            `${mat.original_filename} · ${mat.page_count} pages · ${mat.char_count} chars · Subject: ${mat.subject || "Not analyzed yet"}`;

        const statusChip = document.getElementById("leSelectedStatus");
        statusChip.className = statusChipClass(mat.processing_status);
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
       Topic Study Studio
       ---------------------------------------------------------------------- */
    function renderEvaluationResult(container, result) {
        const scoreGrid = createEl("div", "ai-score-grid");
        [
            { label: "Overall", value: `${result.overall_score}/100`, overall: true },
            { label: "Correctness", value: `${result.correctness_score}` },
            { label: "Coverage", value: `${result.concept_coverage_score}` },
            { label: "Accuracy", value: `${result.technical_accuracy_score}` },
            { label: "Clarity", value: `${result.clarity_score}` },
        ].forEach(function (entry) {
            const box = createEl("div", entry.overall ? "ai-score-box is-overall" : "ai-score-box");
            box.appendChild(createEl("strong", "", entry.value));
            box.appendChild(createEl("span", "", entry.label));
            scoreGrid.appendChild(box);
        });
        container.appendChild(scoreGrid);

        if (result.concept_coverage) {
            const b = createEl("div", "ai-block");
            b.appendChild(createEl("h4", "", "Concept Coverage"));
            b.appendChild(createEl("p", "", result.concept_coverage));
            container.appendChild(b);
        }
        if (result.technical_accuracy) {
            const b = createEl("div", "ai-block");
            b.appendChild(createEl("h4", "", "Technical Accuracy"));
            b.appendChild(createEl("p", "", result.technical_accuracy));
            container.appendChild(b);
        }
        if (result.clarity) {
            const b = createEl("div", "ai-block");
            b.appendChild(createEl("h4", "", "Clarity"));
            b.appendChild(createEl("p", "", result.clarity));
            container.appendChild(b);
        }
        if (result.missing_concepts && result.missing_concepts.length) {
            const b = createEl("div", "ai-block");
            b.appendChild(createEl("h4", "", "Missing Concepts"));
            const chips = createEl("div", "ai-chip-list");
            result.missing_concepts.forEach(function (c) {
                chips.appendChild(createEl("span", "tag", c));
            });
            b.appendChild(chips);
            container.appendChild(b);
        }
        if (result.improvement_suggestions && result.improvement_suggestions.length) {
            const b = createEl("div", "ai-block");
            b.appendChild(createEl("h4", "", "Suggestions"));
            const ul = createEl("ul", "ai-bullet-list");
            result.improvement_suggestions.forEach(function (s) {
                ul.appendChild(createEl("li", "", s));
            });
            b.appendChild(ul);
            container.appendChild(b);
        }
        if (result.feedback_text) {
            const b = createEl("div", "ai-block");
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
            const box = createEl("div", "le-question-box");
            box.appendChild(createEl("h5", "", `Q${idx + 1}. ${q.question}`));
            if (q.expected_concepts && q.expected_concepts.length) {
                const chips = createEl("div", "ai-chip-list");
                q.expected_concepts.forEach(function (c) {
                    chips.appendChild(createEl("span", "tag tag-teal", c));
                });
                box.appendChild(chips);
            }

            const textarea = createEl("textarea", "form-input form-textarea");
            textarea.rows = 2;
            textarea.placeholder = "Type your answer (English or Telugu-English code-mix accepted)...";

            const submitBtn = createEl("button", "btn btn-primary btn-sm", "Submit Answer");
            submitBtn.type = "button";
            const evalOut = createEl("div", "ai-output is-hidden");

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

        const studio = document.getElementById("leStudyStudio");
        studio.classList.remove("is-hidden");
        document.getElementById("leStudyModuleLabel").textContent = topic.module_title || "Module";
        document.getElementById("leStudyTopicTitle").textContent = topic.title;
        document.getElementById("leStudyTopicDesc").textContent = topic.description || "";

        const chip = document.getElementById("leStudyStatusChip");
        chip.className = statusChipClass(topic.status);
        chip.textContent = topic.status.replace("_", " ");

        if (!preserveOutputs) {
            document.getElementById("leSourceNote").classList.add("is-hidden");
            const expOut = document.getElementById("leStudyExplainOutput");
            expOut.textContent = "";
            expOut.classList.add("is-hidden");
            if (topic.assessments && topic.assessments.length) {
                state.activeAssessment = topic.assessments[0];
                renderPracticeAssessment(state.activeAssessment);
            } else {
                state.activeAssessment = null;
                renderPracticeAssessment(null);
            }
        }

        // Render past results across assessments
        const pastBox = document.getElementById("lePastResultsBox");
        const pastList = document.getElementById("lePastResultsList");
        pastList.textContent = "";
        const allResults = [];
        (topic.assessments || []).forEach(function (a) {
            (a.results || []).forEach(function (r) { allResults.push(r); });
        });
        if (allResults.length) {
            allResults.slice(0, 5).forEach(function (r) {
                const row = createEl("div", "le-question-box");
                row.appendChild(createEl("strong", "", `${r.overall_score}/100 — ${r.question_text}`));
                row.appendChild(createEl("p", "le-material-meta", `Your answer: ${r.student_answer}`));
                if (r.feedback_text) {
                    row.appendChild(createEl("p", "le-material-meta", `Feedback: ${r.feedback_text}`));
                }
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
                    const result = await apiFetch("/api/materials/upload", {
                        method: "POST",
                        body: formData,
                    });
                    if (!result.ok) {
                        showBanner("error", result.data.message || "PDF upload failed.");
                        return;
                    }
                    uploadForm.reset();
                    showBanner("success", result.data.message || "PDF uploaded.");
                    await Promise.all([loadMaterials(), loadProgress()]);
                    if (result.data.material && result.data.material.id) {
                        await selectMaterial(result.data.material.id);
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
                    const result = await apiFetch(`/api/materials/${state.selectedMaterial.id}/process`, {
                        method: "POST",
                    });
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
                        body: JSON.stringify({
                            learning_goal: goal,
                            available_time: time,
                            current_knowledge: level,
                        }),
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
                setBtnLoading(explainBtn, true, "Explaining...", "Generate Grounded Explanation");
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
                        const b = createEl("div", "ai-block");
                        b.appendChild(createEl("h4", "", pair[0]));
                        b.appendChild(createEl("p", "", pair[1] || ""));
                        out.appendChild(b);
                    });

                    const cBlock = createEl("div", "ai-block");
                    cBlock.appendChild(createEl("h4", "", "Important Concepts"));
                    const chips = createEl("div", "ai-chip-list");
                    (exp.important_concepts || []).forEach(function (c) {
                        chips.appendChild(createEl("span", "tag tag-teal", c));
                    });
                    cBlock.appendChild(chips);
                    out.appendChild(cBlock);

                    const rBlock = createEl("div", "ai-block");
                    rBlock.appendChild(createEl("h4", "", "Short Recap"));
                    rBlock.appendChild(createEl("p", "", exp.short_recap || ""));
                    out.appendChild(rBlock);

                    out.classList.remove("is-hidden");
                    document.dispatchEvent(
                        new CustomEvent("skillforge:explanation-ready", {
                            detail: {
                                explanation: exp,
                                language: document.getElementById("leStudyLang").value,
                            },
                        })
                    );
                    await loadProgress();
                } finally {
                    setBtnLoading(explainBtn, false, "Explaining...", "Generate Grounded Explanation");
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
                setBtnLoading(qBtn, true, "Generating...", "Practice Questions");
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
                    setBtnLoading(qBtn, false, "Generating...", "Practice Questions");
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
                    const result = await apiFetch(`/api/learning/topics/${state.activeTopic.id}/complete`, {
                        method: "POST",
                    });
                    if (!result.ok) {
                        showBanner("error", result.data.message || "Could not mark topic complete.");
                        return;
                    }
                    showBanner("success", "Topic marked as completed!");
                    await Promise.all([
                        openTopicStudio(state.activeTopic.id, true),
                        loadProgress(),
                        state.selectedMaterial ? selectMaterial(state.selectedMaterial.id) : Promise.resolve(),
                    ]);
                } finally {
                    completeBtn.disabled = false;
                }
            });
        }
    }

    document.addEventListener("DOMContentLoaded", function () {
        if (!document.getElementById("learning-engine")) return;
        initEvents();
        loadMaterials();
        loadProgress();
    });
})();
