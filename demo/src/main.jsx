import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { APP_LOADERS, appForPath } from "./routes.js";
import "./styles.css";

const LEVELS = ["L0", "L1", "L2", "L3", "L4"];

const BIOREDIRECT = {
  id: "bioredirect",
  name: "BioREDirect / BioRED",
  domain: "Biomedical abstracts",
  status: "TX PASS · SIGNAL FAIL",
  documents: 100,
  candidatePairs: 7047,
  relations: 1118,
  assertions: 1021,
  queries: 133,
  p2Known: 1020,
  p2Unknown: 1,
  predictionF1: 0.5905,
  p1Auto: 283,
  p1Deferred: 738,
  p1Flagged: 32,
  p1Precision: 0.40625,
  p1Criterion: 0.5025465,
  falseDemotions: 19,
  connectedFalseDemotions: 9,
  transactionPaths: 372,
  affectedPaths: 12,
  affectedQueries: 7,
  target: { subject: "methamphetamine", predicate: "Negative correlation", object: "dopaminergic" },
  path: [
    { subject: "deferoxamine", predicate: "Negative correlation", object: "methamphetamine" },
    { subject: "methamphetamine", predicate: "Negative correlation", object: "dopaminergic" },
  ],
};

function Icon({ name, size = 18 }) {
  const paths = {
    graph: <><circle cx="5" cy="6" r="2"/><circle cx="19" cy="5" r="2"/><circle cx="12" cy="19" r="2"/><path d="m7 6 10-1M6.5 8l4.5 9m7-10-5 10"/></>,
    shield: <path d="M12 3 5 6v5c0 4.8 2.8 8.2 7 10 4.2-1.8 7-5.2 7-10V6l-7-3Zm-3 9 2 2 4-5"/>,
    scan: <><path d="M8 4H5a1 1 0 0 0-1 1v3m12-4h3a1 1 0 0 1 1 1v3M8 20H5a1 1 0 0 1-1-1v-3m12 4h3a1 1 0 0 0 1-1v-3"/><path d="M7 12h10"/></>,
    commit: <><path d="M7 4v16m10-16v16M4 8h6m4 8h6"/><circle cx="7" cy="8" r="2"/><circle cx="17" cy="16" r="2"/></>,
    undo: <><path d="M9 7 5 11l4 4"/><path d="M5 11h8a6 6 0 0 1 6 6v1"/></>,
    audit: <><path d="M7 3h10v18H7z"/><path d="M10 8h4m-4 4h4m-4 4h3"/></>,
    hash: <><path d="M10 3 8 21m8-18-2 18M4 9h16M3 15h16"/></>,
    arrow: <path d="m9 18 6-6-6-6"/>,
    check: <path d="m5 12 4 4L19 6"/>,
    alert: <><path d="M12 4 3 20h18L12 4Z"/><path d="M12 9v5m0 3v.1"/></>,
    lock: <><rect x="5" y="10" width="14" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/></>,
    database: <><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/></>,
    chevron: <path d="m9 18 6-6-6-6"/>,
  };
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>;
}

function shortHash(value, length = 10) {
  if (!value) return "—";
  const clean = String(value).replace(/^txn:/, "");
  return clean.length > length + 5 ? `${clean.slice(0, length)}…${clean.slice(-4)}` : clean;
}

function sealPayload(preview) {
  if (!preview?.transaction_id || !preview?.manifest_sha256 || !preview?.query_result_sha256) return null;
  return {
    transaction_id: preview.transaction_id,
    manifest_sha256: preview.manifest_sha256,
    query_result_sha256: preview.query_result_sha256,
  };
}

function Badge({ tone = "neutral", children }) {
  return <span className={`badge badge--${tone}`}>{children}</span>;
}

function Metric({ label, value, detail, testId }) {
  return <div className="metric" data-testid={testId}>
    <span>{label}</span>
    <strong className="metric__value">{value ?? "—"}</strong>
    <small>{detail}</small>
  </div>;
}

function DatasetSwitcher({ selected, onSelect, textStats }) {
  const rows = [
    {
      id: "text2kg",
      name: "Text2KGBench",
      domain: "General knowledge",
      status: "END-TO-END READY",
      detail: `${Number(textStats?.assertions || 24108).toLocaleString()} edges · ${Number(textStats?.queries || 564).toLocaleString()} questions`,
      tone: "success",
    },
    {
      id: BIOREDIRECT.id,
      name: BIOREDIRECT.name,
      domain: BIOREDIRECT.domain,
      status: BIOREDIRECT.status,
      detail: `${BIOREDIRECT.assertions.toLocaleString()} directed edges · ${BIOREDIRECT.queries} graph queries`,
      tone: "warning",
    },
  ];
  return <div className="dataset-switcher" role="tablist" aria-label="데이터셋 선택" data-testid="dataset-switcher">
    {rows.map((row) => <button
      key={row.id}
      type="button"
      role="tab"
      aria-selected={selected === row.id}
      className={`dataset-option ${selected === row.id ? "is-selected" : ""}`}
      data-testid={`dataset-${row.id}`}
      onClick={() => onSelect(row.id)}
    >
      <span className="dataset-option__icon"><Icon name={row.id === "text2kg" ? "graph" : "database"}/></span>
      <span className="dataset-option__copy"><strong>{row.name}</strong><small>{row.domain}</small><em>{row.detail}</em></span>
      <Badge tone={row.tone}>{row.status}</Badge>
    </button>)}
  </div>;
}

function Progress({ job }) {
  if (!job || !["queued", "running"].includes(job.status)) return null;
  return <div className="progress" role="status" data-testid="verified-progress">
    <span className="progress__pulse"/>
    <div><strong>안전 검증을 자동 실행 중입니다</strong><small>전체 등록 경로를 다시 계산하며, 이 단계에서는 아무것도 적용하지 않습니다.</small></div>
    <div className="progress__track"><span style={{ width: `${job.progress || 4}%` }}/></div>
    <code>{job.progress || 0}%</code>
  </div>;
}

function App() {
  const [state, setState] = useState(null);
  const [interactive, setInteractive] = useState(null);
  const [activeJob, setActiveJob] = useState(null);
  const [message, setMessage] = useState(null);
  const [dataset, setDataset] = useState("text2kg");
  const [level, setLevel] = useState("L1");
  const [alpha, setAlpha] = useState(0.5);
  const [beta, setBeta] = useState(0.3);
  const eventSource = useRef(null);
  const operatorMode = useRef(false);
  const requestSequence = useRef(0);
  const autoPolicyKey = useRef(null);
  const autoCompensationKey = useRef(null);

  const loadState = useCallback(async () => {
    const response = await fetch("/api/state", { cache: "no-store" });
    if (!response.ok) throw new Error(`state ${response.status}`);
    const next = await response.json();
    operatorMode.current = Boolean(next.operator_mode);
    setState(next);
    setActiveJob(next.latest_job);
    return next;
  }, []);

  const call = useCallback(async (url, payload = null) => {
    const response = await fetch(url, {
      method: "POST",
      headers: payload ? { "Content-Type": "application/json" } : {},
      body: payload ? JSON.stringify(payload) : undefined,
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.reason || `${response.status}`);
    return data;
  }, []);

  const requestInteractive = useCallback(async (nextLevel, nextAlpha, nextBeta) => {
    const sequence = ++requestSequence.current;
    setInteractive(null);
    try {
      const result = await call("/api/preview/interactive", {
        target_level: nextLevel,
        alpha: nextAlpha,
        beta: nextBeta,
      });
      if (sequence !== requestSequence.current) return null;
      setInteractive(result);
      return result;
    } catch (error) {
      if (sequence === requestSequence.current) setMessage({ tone: "error", text: error.message });
      return null;
    }
  }, [call]);

  const watchJob = useCallback((job) => {
    setActiveJob(job);
    setMessage(null);
    if (eventSource.current) eventSource.current.close();
    const source = new EventSource(`/api/jobs/${encodeURIComponent(job.job_id)}/events`);
    eventSource.current = source;
    source.addEventListener("progress", async (event) => {
      const next = JSON.parse(event.data);
      setActiveJob(next);
      if (!["completed", "error"].includes(next.status)) return;
      source.close();
      await loadState();
      const english = {
        verify_policy: "Preview verified against full recomputation. Inputs and result are sealed.",
        commit_policy: "Applied exactly the reviewed change.",
        verify_compensation: "Revert preview verified. Only this edge will change.",
        commit_compensation: "Reverted this edge only and appended an audit event.",
      };
      if (next.status === "error") {
        setMessage({ tone: "error", text: next.error?.reason || (operatorMode.current ? "Verification failed." : "안전 검증에 실패했습니다.") });
      } else if (operatorMode.current) {
        setMessage({ tone: "success", text: english[next.operation] || "Done." });
      } else if (next.operation === "verify_policy") {
        setMessage({ tone: "success", text: "자동 검증 완료. 검토한 입력과 결과가 고정됐습니다." });
      } else if (next.operation === "commit_policy") {
        setMessage({ tone: "success", text: "검토한 정책 변경만 적용했습니다. 복구 가능성을 자동 검사합니다." });
      } else if (next.operation === "verify_compensation") {
        setMessage({ tone: "success", text: "선택 복구 검증 완료. 관계없는 edge는 변경되지 않습니다." });
      } else if (next.operation === "commit_compensation") {
        setMessage({ tone: "success", text: "오판 edge만 복구했고 감사 기록을 추가했습니다." });
      } else if (next.operation === "reconcile_preview") {
        setMessage({ tone: "success", text: "Verified preview prepared. 자동 운영 검토는 적용이나 복구를 수행하지 않았습니다." });
      } else {
        setMessage({ tone: "success", text: "자동 검토 결과를 준비했습니다." });
      }
    });
    source.onerror = () => source.close();
  }, [loadState]);

  const startJob = useCallback(async (url, payload = null) => {
    const operation = url.split("/api/jobs/")[1]?.replaceAll("/", "_") || "operation";
    setActiveJob({ operation, status: "queued", progress: 0 });
    try {
      const job = await call(url, payload);
      watchJob(job);
    } catch (error) {
      setActiveJob(null);
      setMessage({ tone: "error", text: error.message });
    }
  }, [call, watchJob]);

  useEffect(() => {
    loadState().then((next) => {
      const target = next.current_policy.level === "L0" ? "L1" : next.current_policy.level;
      const nextAlpha = Number(next.current_policy.alpha ?? 0.5);
      const nextBeta = Number(next.current_policy.beta ?? 0.3);
      setLevel(target);
      setAlpha(nextAlpha);
      setBeta(nextBeta);
      return requestInteractive(target, nextAlpha, nextBeta);
    }).catch((error) => setMessage({ tone: "error", text: error.message }));
    return () => {
      requestSequence.current += 1;
      if (eventSource.current) eventSource.current.close();
    };
  }, [loadState, requestInteractive]);

  const busy = Boolean(state?.actions?.busy) || ["queued", "running"].includes(activeJob?.status);
  const caseData = state?.selected_case;
  const catalog = state?.catalog;
  const policyPreview = state?.latest?.policy_preview;
  const compensationPreview = state?.latest?.compensation_preview;
  const reconcilerDecision = state?.latest?.reconciler_decision;
  const policySeal = sealPayload(policyPreview);
  const compensationSeal = sealPayload(compensationPreview);
  const interactiveMatches = interactive?.to_policy?.level === level
    && Number(interactive?.to_policy?.alpha) === Number(alpha)
    && Number(interactive?.to_policy?.beta) === Number(beta);
  const policySealMatches = Boolean(state?.actions?.can_commit_policy)
    && policyPreview?.equivalent
    && policyPreview?.to_policy?.level === level
    && Number(policyPreview?.to_policy?.alpha) === Number(alpha)
    && Number(policyPreview?.to_policy?.beta) === Number(beta);
  const canApply = Boolean(policySeal && policySealMatches && interactiveMatches && !busy);
  const canRestore = Boolean(
    state?.actions?.can_commit_compensation
    && compensationSeal
    && compensationPreview?.target_assertion_id === caseData?.target_assertion_id
    && !busy,
  );
  const proof = state?.latest?.compensation_commit?.compensation_proof;
  const selectedProof = proof?.target_assertion_id === caseData?.target_assertion_id ? proof : null;
  const targetIndex = Math.max(0, caseData?.path_edges?.findIndex((edge) => edge.assertion_id === caseData.target_assertion_id) ?? 0);
  const targetEdge = caseData?.path_edges?.[targetIndex];
  const p1 = targetEdge?.signals?.find((row) => row.signal === "P1");
  const p2 = targetEdge?.signals?.find((row) => row.signal === "P2");
  const offline = caseData?.offline_audit;
  const currentChanged = state?.current_policy?.level !== "L0";
  const restored = Boolean(
    selectedProof?.target_profile_exact
    && selectedProof?.non_target_unchanged
    && state?.selected_current_profile?.status === "active",
  );

  useEffect(() => {
    if (
      dataset !== "text2kg" || !state || !interactiveMatches || busy
      || state.current_policy.level !== "L0" || canApply
    ) return;
    const key = `${level}:${alpha}:${beta}:${state.selected_case?.target_assertion_id}`;
    if (autoPolicyKey.current === key) return;
    autoPolicyKey.current = key;
    startJob("/api/jobs/policy/verify", { target_level: level, alpha, beta });
  }, [alpha, beta, busy, canApply, dataset, interactiveMatches, level, startJob, state]);

  useEffect(() => {
    if (
      dataset !== "text2kg" || !state || !caseData || busy || !currentChanged || restored || canRestore
      || !state.actions?.can_verify_compensation
    ) return;
    const key = `${state.current_profiles_sha256}:${caseData?.target_assertion_id}`;
    if (autoCompensationKey.current === key) return;
    autoCompensationKey.current = key;
    startJob("/api/jobs/compensation/verify", { assertion_id: caseData.target_assertion_id });
  }, [busy, canRestore, caseData, currentChanged, dataset, restored, startJob, state]);

  const selectCase = async (assertionId) => {
    try {
      const next = await call("/api/cases/select", { assertion_id: assertionId });
      setState(next);
      autoPolicyKey.current = null;
      autoCompensationKey.current = null;
      await requestInteractive(level, alpha, beta);
    } catch (error) {
      setMessage({ tone: "error", text: error.message });
    }
  };

  const changePolicy = async (nextLevel, nextAlpha, nextBeta) => {
    if (!(nextBeta < nextAlpha)) return;
    setLevel(nextLevel);
    setAlpha(nextAlpha);
    setBeta(nextBeta);
    autoPolicyKey.current = null;
    await requestInteractive(nextLevel, nextAlpha, nextBeta);
  };

  const applyPolicy = () => {
    if (!policySeal) return;
    startJob("/api/jobs/policy/commit", { ...policySeal, target_level: policyPreview.to_policy.level });
  };

  const restoreEdge = () => {
    if (!compensationSeal) return;
    startJob("/api/jobs/compensation/commit", { ...compensationSeal, assertion_id: caseData.target_assertion_id });
  };

  const textStats = useMemo(() => ({
    assertions: state?.reconciler?.workload?.assertion_count || 24108,
    queries: catalog?.registered_workload?.query_count || 564,
  }), [catalog, state]);

  if (state?.operator_mode) {
    return <OperatorView
      state={state}
      interactive={interactive}
      activeJob={activeJob}
      message={message}
      busy={busy}
      canApply={canApply}
      currentChanged={currentChanged}
      applyPolicy={applyPolicy}
      startJob={startJob}
    />;
  }

  if (!state || !caseData || !targetEdge) {
    return <main className="boot"><Icon name="shield" size={26}/><strong>데모 데이터를 연결하고 있습니다</strong><span>로컬 artifact만 사용합니다.</span></main>;
  }

  return <div className="app-shell">
    <header className="topbar">
      <a className="brand" href="#top"><span className="brand__mark"><Icon name="shield"/></span><span><strong>EdgeProbation</strong><small>검토 가능한 KG 정책 변경</small></span></a>
      <div className="topbar__status"><span className="status-dot"/>로컬 실행 · 외부 호출 0</div>
    </header>

    <main id="top" className="page">
      <section className="hero">
        <div>
          <Badge tone="primary">AUTOMATED REVIEW</Badge>
          <h1>검증기의 판단을 바로 적용하지 않습니다.</h1>
          <p>어떤 관계가 의심됐고, 그 관계를 약하게 만들면 어떤 경로와 질문이 영향을 받는지 자동으로 계산합니다. 사람은 결과를 보고 <b>적용</b>하거나, 나중에 오판으로 확인되면 <b>그 관계만 복구</b>합니다.</p>
        </div>
        <div className="hero__promise">
          <span>자동 처리</span>
          <strong>관계 → 경로 → 질문 → 안전 검증</strong>
          <small>원본 KG는 수정하지 않습니다.</small>
        </div>
      </section>

      <DatasetSwitcher selected={dataset} onSelect={setDataset} textStats={textStats}/>
      <Progress job={activeJob}/>
      {message && <div className={`notice notice--${message.tone}`} data-testid="notice"><Icon name={message.tone === "error" ? "alert" : "check"}/><span>{message.text}</span></div>}

      {dataset === "bioredirect" ? <BioREDirectView/> : <>
        <section className="automation-card" data-testid="demo-guide">
          <div className="section-heading">
            <div><span className="eyebrow">자동화 상태</span><h2>분석과 검증은 시스템이, 결정은 사람이</h2></div>
            <Badge tone={canApply || currentChanged ? "success" : "warning"}>{busy ? "검증 중" : canApply ? "적용 준비됨" : currentChanged ? "적용 완료" : "분석 중"}</Badge>
          </div>
          <ol className="automation-steps" data-testid="workflow-rail">
            <li className="is-done"><span><Icon name="scan"/></span><div><strong>1. 의심 관계 확인</strong><small>P1 {p1?.label || "없음"} · P2 {p2?.label || "해당 없음"}</small></div></li>
            <li className={interactive ? "is-done" : "is-active"}><span><Icon name="graph"/></span><div><strong>2. 영향 자동 추적</strong><small>{interactive ? `${interactive.affected_path_count.toLocaleString()}개 경로 · ${interactive.affected_query_count.toLocaleString()}개 질문` : "계산 중"}</small></div></li>
            <li className={policySealMatches || currentChanged ? "is-done" : "is-active"}><span><Icon name="shield"/></span><div><strong>3. 전체 경로 안전 검증</strong><small>{policySealMatches || currentChanged ? "검토 후 입력 변경 없음" : "exhaustive replay 중"}</small></div></li>
            <li className={currentChanged ? "is-done" : ""}><span><Icon name="commit"/></span><div><strong>4. 사람의 결정</strong><small>{currentChanged ? "검토한 변경만 적용됨" : "적용 전 대기"}</small></div></li>
          </ol>
        </section>

        <section className="story-grid">
          <article className="story-card story-card--primary">
            <div className="section-heading section-heading--compact"><div><span className="eyebrow">지금 보고 있는 사례</span><h2>무엇이 의심됐나?</h2></div><Badge tone="warning">검증기 판단</Badge></div>
            <blockquote>“{targetEdge.source_span || "Source span unavailable"}”</blockquote>
            <div className="relation-card" data-testid="predicted-triple">
              <span>{targetEdge.subject}</span><strong>— {targetEdge.predicate} →</strong><span>{targetEdge.object}</span>
            </div>
            <div className="plain-explanation">
              <Icon name="alert"/>
              <p>문서 근거 검사기(P1)가 이 관계를 <b>{p1?.label || "판정 없음"}</b>로 보았습니다. 현재 데모 정책은 이 판단을 받으면 관계를 삭제하지 않고 검색 우선순위만 낮춥니다.</p>
            </div>
            <div className="case-picker" data-testid="case-catalog">
              {catalog.cases.map((item) => <button key={item.target_assertion_id} data-testid={`case-card-${item.ordinal}`} aria-pressed={item.target_assertion_id === caseData.target_assertion_id} onClick={() => selectCase(item.target_assertion_id)}>
                <span>사례 {item.ordinal}</span><strong>{item.path_edges.map((edge) => edge.predicate).join(" → ")}</strong>
              </button>)}
            </div>
          </article>

          <article className="story-card">
            <div className="section-heading section-heading--compact"><div><span className="eyebrow">영향 설명</span><h2>무엇이 달라지나?</h2></div><Badge tone="primary">자동 계산</Badge></div>
            <div className="question-card">
              <span>영향받는 등록 질문</span>
              <h3>{caseData.question}</h3>
              {caseData.answer && <small>평가용 정답: {caseData.answer.replaceAll("_", " ")}</small>}
            </div>
            <div className="path-flow" data-testid="path-flow">
              {caseData.path_edges.map((edge, index) => <React.Fragment key={edge.assertion_id}>
                <div className={edge.assertion_id === caseData.target_assertion_id ? "path-node is-target" : "path-node"}>
                  <small>HOP {index + 1}{edge.assertion_id === caseData.target_assertion_id ? " · 의심 관계" : ""}</small>
                  <strong>{edge.subject}</strong><span>{edge.predicate}</span><strong>{edge.object}</strong>
                </div>
                {index < caseData.path_edges.length - 1 && <span className="path-join"><Icon name="arrow"/><small>같은 entity로 연결</small></span>}
              </React.Fragment>)}
            </div>
            <div className="surface-change">
              <div><span>적용 전</span><strong data-testid="current-surface">{state.selected_current_path.surface}</strong><small>이 경로를 기본 답변 후보에서 사용</small><b data-testid="current-rank">{state.selected_current_path.rank ?? "—"}</b></div>
              <Icon name="arrow" size={22}/>
              <div className="surface-change__after"><span>적용 후</span><strong data-testid="preview-surface">{interactive?.selected_case?.after?.surface || state.selected_current_path.surface}</strong><small>별도 검토 영역으로 이동</small><b data-testid="preview-rank">{interactive?.selected_case?.after?.rank ?? "—"}</b></div>
            </div>
            <p className="rank-note" data-testid="surface-rank-note">Main과 Probation의 순위는 각각의 영역 안에서만 비교합니다.</p>
          </article>
        </section>

        <section className="impact-strip">
          <Metric label="상태가 바뀌는 관계" value={interactive?.changed_assertion_count?.toLocaleString()} detail="원본 삭제 없음" testId="changed-edges"/>
          <Metric label="영향받는 경로" value={interactive?.affected_path_count?.toLocaleString()} detail="등록된 2-hop 경로" testId="affected-paths"/>
          <Metric label="영향받는 질문" value={interactive?.affected_query_count?.toLocaleString()} detail="현재 workload 범위" testId="affected-queries"/>
        </section>

        <section className="decision-card">
          <div>
            <span className="eyebrow">사람의 결정 1</span>
            <h2>{currentChanged ? "검토한 변경이 적용됐습니다." : "이 영향을 확인하고 적용할까요?"}</h2>
            <p>{currentChanged ? "원본 관계는 그대로이며 EdgeProfile overlay만 변경됐습니다. 이제 사후 평가가 오판 여부를 확인합니다." : "시스템은 입력과 결과가 변하지 않았음을 자동 검증했습니다. 적용 버튼은 방금 검토한 결과에만 묶입니다."}</p>
          </div>
          <button className="button button--primary" data-testid="commit-policy" disabled={!canApply} onClick={applyPolicy}><Icon name="commit"/>{currentChanged ? "적용 완료" : canApply ? "검토한 변경 적용" : "자동 검증 대기"}</button>
        </section>

        <section className="recovery-grid">
          {offline && <article className="recovery-card">
            <div className="section-heading section-heading--compact"><div><span className="eyebrow">사후 확인</span><h2>이 판단은 실제로 오판이었나?</h2></div><Badge tone={offline?.verdict === "FALSE_DEMOTION_CONFIRMED" ? "error" : "warning"}>{offline?.verdict === "FALSE_DEMOTION_CONFIRMED" ? "오판 확인" : "미확인"}</Badge></div>
            <p>실행 당시 정책은 gold를 보지 않았습니다. 적용 이후 별도 평가에서 benchmark의 정답 관계와 비교합니다.</p>
            <div className="audit-compare" data-testid="offline-audit">
              <div><span>실행 당시 P1</span><strong>{offline?.runtime_signal_label || "—"}</strong></div>
              <Icon name="arrow"/>
              <div data-testid="reference-triple"><span>사후 benchmark</span><strong>{offline?.benchmark_label || "—"}</strong></div>
            </div>
            <small>정책이 틀린 관계를 강등한 false demotion입니다. 이 gold label은 정책 결정 입력으로 사용되지 않았습니다.</small>
          </article>}

          <article className="recovery-card recovery-card--action">
            <span className="eyebrow">사람의 결정 2</span>
            <h2>오판 관계만 복구할까요?</h2>
            <p>전체 그래프를 과거 snapshot으로 되돌리지 않습니다. 선택한 관계 하나를 복구하고 나머지 profile hash가 그대로인지 자동 검사합니다.</p>
            <button className="button button--restore" data-testid="commit-compensation" disabled={!canRestore} onClick={restoreEdge}><Icon name="undo"/>{restored ? "복구 완료" : canRestore ? "이 관계만 복구" : currentChanged ? "복구 안전성 확인 중" : "정책 적용 후 사용 가능"}</button>
            {selectedProof && <ul className="proof-list" data-testid="compensation-proof">
              <li><span>선택 관계 원상 복구</span><strong>{selectedProof.target_profile_exact ? "PASS" : "FAIL"}</strong></li>
              <li><span>영향 경로 Main 복귀</span><strong>{selectedProof.after_path?.surface === "main" ? "PASS" : "FAIL"}</strong></li>
              <li><span>관계없는 edge 변경 없음</span><strong>{selectedProof.non_target_unchanged ? "PASS" : "FAIL"}</strong></li>
              <li><span>검토 결과와 적용 결과 일치</span><strong>{selectedProof.preview_commit_exact ? "PASS" : "FAIL"}</strong></li>
            </ul>}
          </article>
        </section>

        {state.reconciler?.available && <section className="reconciler-card" data-testid="proof-carrying-reconciler">
          <div>
            <span className="eyebrow">선택 기능 · 자동 운영 검토</span>
            <h2>승인 범위 안에서 verified preview까지만 자동 준비합니다.</h2>
            <p>prediction-only probes를 재구성하고 모든 입력을 확인합니다. 564 gold-derived evaluation questions are not controller inputs. 이 기능은 never commits or restores automatically이며 writes only a review artifact.</p>
          </div>
          <button className="button button--secondary" data-testid="prepare-reconciler-preview" disabled={busy || !state.actions?.can_reconcile_preview} onClick={() => startJob("/api/jobs/policy/reconcile-preview")}><Icon name="shield"/>자동 검토 준비</button>
          {reconcilerDecision && <div className="reconciler-proof" data-testid="reconciler-proof">
            <Badge tone={reconcilerDecision.outcome === "VERIFIED_PREVIEW" ? "success" : "warning"}>{reconcilerDecision.outcome}</Badge>
            <span>추천 정책 <strong data-testid="reconciler-target-level">{reconcilerDecision.selected_target?.level || "—"}</strong></span>
            <span>Commit performed <strong>{reconcilerDecision.commit_performed ? "YES" : "NO"}</strong></span>
            <code title={reconcilerDecision.decision_sha256}>{shortHash(reconcilerDecision.decision_sha256)}</code>
          </div>}
        </section>}

        <details className="technical-details">
          <summary><span><Icon name="hash"/>기술 세부사항</span><small>정책 레벨, 입력 seal, 내부 ID</small></summary>
          <div className="technical-grid">
            <div className="technical-panel" data-testid="policy-level-guide">
              <h3>고급 정책 설정</h3>
              <label>정책 레벨 <strong data-testid="target-level">{level}</strong><input data-testid="policy-slider" type="range" min="0" max={LEVELS.length - 1} value={LEVELS.indexOf(level)} disabled={busy || currentChanged} onChange={(event) => changePolicy(LEVELS[Number(event.target.value)], alpha, beta)}/></label>
              <div className="weight-row"><label>α<select data-testid="alpha-select" value={alpha} disabled={busy || currentChanged} onChange={(event) => changePolicy(level, Number(event.target.value), beta)}>{[0.5, 0.7, 0.9].map((value) => <option key={value}>{value}</option>)}</select></label><label>β<select data-testid="beta-select" value={beta} disabled={busy || currentChanged} onChange={(event) => changePolicy(level, alpha, Number(event.target.value))}>{[0.2, 0.3, 0.5, 0.7].filter((value) => value < alpha).map((value) => <option key={value}>{value}</option>)}</select></label></div>
              <p>기본 데모는 L1에서 P1 UNSUPPORTED 관계만 낮춥니다. Deprecated도 삭제가 아닙니다.</p>
            </div>
            <div className="technical-panel">
              <h3>입력 변경 방지</h3>
              {policySeal ? <dl className="hash-list" data-testid="sealed-hashes">
                <div><dt>Transaction</dt><dd data-testid="sealed-transaction">{policyPreview.transaction_id}</dd></div>
                <div><dt>Input seal</dt><dd data-testid="sealed-input-seal">{policyPreview.manifest_sha256}</dd></div>
                <div><dt>Result</dt><dd data-testid="sealed-result">{policyPreview.query_result_sha256}</dd></div>
              </dl> : <p>자동 검증이 끝나면 세부 hash가 표시됩니다.</p>}
              <button className="button button--secondary" data-testid="verify-policy" disabled={busy || currentChanged} onClick={() => startJob("/api/jobs/policy/verify", { target_level: level, alpha, beta })}>안전 검증 다시 실행</button>
              <button className="button button--secondary" data-testid="verify-compensation" disabled={busy || !currentChanged} onClick={() => startJob("/api/jobs/compensation/verify", { assertion_id: caseData.target_assertion_id })}>복구 검증 다시 실행</button>
            </div>
          </div>
          {state.test_mode && <button className="button button--danger" data-testid="inject-stale" disabled={!canRestore && !canApply} onClick={() => call("/api/testing/stale-source")}>테스트: 검토 후 입력 변경</button>}
        </details>

        {state.review_available && <ReviewQueue enabled={currentChanged} refreshKey={state.current_profiles_sha256 || state.audit_events.length}/>}

        <section className="audit-panel">
          <div className="section-heading section-heading--compact"><div><span className="eyebrow">감사 기록</span><h2>적용과 복구는 지워지지 않는 새 이력입니다.</h2></div><Badge tone="neutral">{state.audit_events.length} EVENTS</Badge></div>
          {state.audit_events.length ? <div className="audit-list">{state.audit_events.map((event, index) => <div key={event.event_id}><span>{String(index + 1).padStart(2, "0")}</span><strong>{event.action}</strong><small>{event.responsible_query_ids?.length || 0}개 등록 질문</small><code>{shortHash(event.segment_sha256)}</code></div>)}</div> : <p className="empty-state">아직 적용된 변경이 없습니다. Preview와 자동 검증은 감사 이벤트를 만들지 않습니다.</p>}
        </section>

        <div className="denominator-data" aria-hidden="true"><span data-testid="coverage-query-count">{catalog.registered_workload.affected_query_count}</span><span data-testid="gold-case-count">{catalog.gold_required?.case_count ?? ""}</span></div>
      </>}
    </main>
  </div>;
}

function validatorPath(path) {
  if (path === "LLM_ESCALATION") return "LLM";
  if (path === "AUTO") return "NLI";
  return "—";
}

function ReviewQueue({ enabled, refreshKey, revert }) {
  const [rows, setRows] = useState([]);
  const [meta, setMeta] = useState(null);
  const [queueError, setQueueError] = useState(null);
  const [cardError, setCardError] = useState(null);
  const initialSelection = typeof window !== "undefined" ? new URLSearchParams(window.location.hash.replace(/^#/, "")).get("card") : null;
  const [selected, setSelected] = useState(initialSelection);
  const [card, setCard] = useState(null);
  const [openedAt, setOpenedAt] = useState(null);
  const [decisionError, setDecisionError] = useState(null);

  const loadPage = useCallback(async (cursor, signal) => {
    const response = await fetch(`/api/queue?limit=50&cursor=${cursor}`, { cache: "no-store", signal });
    const data = await response.json();
    if (!response.ok) throw new Error(data.reason || `${response.status}`);
    return data;
  }, []);

  useEffect(() => {
    if (!enabled) { setRows([]); setMeta(null); setCard(null); return undefined; }
    const controller = new AbortController();
    loadPage(0, controller.signal)
      .then((data) => {
        setRows(data.items);
        setMeta(data);
        setQueueError(null);
        setSelected((current) => current || data.items[0]?.assertion_id || null);
      })
      .catch((err) => { if (err.name !== "AbortError") setQueueError(err.message); });
    return () => controller.abort();
  }, [enabled, refreshKey, loadPage]);

  useEffect(() => {
    if (!enabled || !selected) return undefined;
    const controller = new AbortController();
    setCard(null);
    fetch(`/api/assertions/${encodeURIComponent(selected)}/card`, { cache: "no-store", signal: controller.signal })
      .then(async (response) => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.reason || `${response.status}`);
        setCard(data);
        setOpenedAt(new Date().toISOString());
        setDecisionError(null);
        setCardError(null);
      })
      .catch((err) => { if (err.name !== "AbortError") setCardError(err.message); });
    return () => controller.abort();
  }, [enabled, selected, refreshKey]);

  const decide = async (verdict) => {
    if (!card) return false;
    try {
      const response = await fetch(`/api/assertions/${encodeURIComponent(card.assertion_id)}/decision`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ verdict, client_opened_at: openedAt }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.reason || `${response.status}`);
      setCard((current) => current && current.assertion_id === card.assertion_id ? { ...current, decision: data.decision } : current);
      setDecisionError(null);
      return true;
    } catch (err) { setDecisionError(err.message); return false; }
  };

  // With revert available, "wrong" is recorded by the prepare-revert button itself, so the row offers only the other two.
  const verdicts = revert
    ? [["VALIDATOR_RIGHT", "Validator right"], ["UNSURE", "Unsure"]]
    : [["VALIDATOR_RIGHT", "Validator right"], ["VALIDATOR_WRONG", "Validator wrong"], ["UNSURE", "Unsure"]];

  const loadMore = () => {
    if (meta?.next_cursor == null) return;
    loadPage(meta.next_cursor)
      .then((data) => { setRows((current) => current.concat(data.items)); setMeta(data); setQueueError(null); })
      .catch((err) => setQueueError(err.message));
  };

  if (!enabled) {
    return <section className="review-panel" data-testid="review-queue">
      <div className="section-heading section-heading--compact"><div><span className="eyebrow">Review queue</span><h2>Apply a policy to see which demotions change retrieval.</h2></div></div>
    </section>;
  }
  return <section className="review-panel" data-testid="review-queue">
    <div className="section-heading section-heading--compact">
      <div><span className="eyebrow">Review queue</span><h2>Which demotions change what retrieval displays?</h2></div>
      {meta && <Badge tone="primary">{meta.impactful_total.toLocaleString()} OF {meta.total.toLocaleString()} CHANGE A DISPLAYED LIST</Badge>}
    </div>
    {queueError && <div className="notice notice--error"><Icon name="alert"/><span>{queueError}</span></div>}
    <div className="review-grid">
      <div>
        <ol className="review-list" data-testid="review-list">
          {rows.map((row) => <li key={row.assertion_id}>
            <button type="button" aria-pressed={row.assertion_id === selected} onClick={() => setSelected(row.assertion_id)}>
              <b className="review-impact" title={`Rank-weighted impact (queue order): ${(row.impact.weighted ?? 0).toFixed(2)} · registered queries whose displayed lists change: ${row.impact.score}`}>{(row.impact.weighted ?? 0).toFixed(2)}</b>
              <span className="review-triple"><strong>{row.triple.subject}</strong> — {row.triple.predicate} → <strong>{row.triple.object}</strong></span>
              <small>{row.validator.label || "no P1 label"} · {validatorPath(row.validator.path)}{row.compensated ? " · restored" : ""}</small>
            </button>
          </li>)}
        </ol>
        {meta && <div className="review-more">
          <small>Showing {rows.length.toLocaleString()} of {meta.total.toLocaleString()}</small>
          {meta.next_cursor != null && <button type="button" className="button button--secondary" onClick={loadMore}>Load 50 more</button>}
        </div>}
      </div>
      <article className="evidence-card" data-testid="evidence-card">
        {cardError && <div className="notice notice--error"><Icon name="alert"/><span>{cardError}</span></div>}
        {!card ? <p className="empty-state">Select a demotion to inspect its evidence.</p> : <>
          <span className="eyebrow">Evidence</span>
          <blockquote>“{card.source.text || "Source sentence unavailable"}”</blockquote>
          <div className="relation-card"><span>{card.triple.subject}</span><strong>— {card.triple.predicate} →</strong><span>{card.triple.object}</span></div>
          <dl className="evidence-facts">
            <div><dt>Validator</dt><dd>{card.validator.label || "no P1 label"} via {card.validator.path === "LLM_ESCALATION" ? "LLM escalation" : card.validator.path === "AUTO" ? "NLI" : "unknown path"}{card.validator.reason_code ? ` (${card.validator.reason_code.replaceAll("_", " ").toLowerCase()})` : ""}</dd></div>
            {card.validator.nli_probabilities && <div><dt>NLI</dt><dd>entail {card.validator.nli_probabilities.entailment.toFixed(2)} · neutral {card.validator.nli_probabilities.neutral.toFixed(2)} · contradict {card.validator.nli_probabilities.contradiction.toFixed(2)}</dd></div>}
            {card.status === "active"
              ? <div><dt>Status</dt><dd>Reverted; this edge is active again. Path positions below show the commit, then now.</dd></div>
              : <div><dt>Restoring only this edge</dt><dd>changes the displayed lists of {card.solo_revert_effect} registered {card.solo_revert_effect === 1 ? "query" : "queries"}</dd></div>}
          </dl>
          <div className="verdict-row" data-testid="card-verdict">
            <span>Your judgment</span>
            {verdicts.map(([value, label]) =>
              <button type="button" key={value} className="button button--secondary" data-testid={`verdict-${value.toLowerCase()}`}
                aria-pressed={card.decision?.verdict === value} onClick={() => decide(value)}>{label}</button>)}
            {revert && card.decision?.verdict === "VALIDATOR_WRONG" && <small data-testid="verdict-recorded-wrong">Recorded: validator wrong</small>}
          </div>
          {decisionError && <div className="notice notice--error"><Icon name="alert"/><span>{decisionError}</span></div>}
          {revert && <RevertControls card={card} revert={revert} markWrong={() => decide("VALIDATOR_WRONG")}/>}
          {card.companion_demoted && <div className="notice notice--warning"><Icon name="alert"/><span>On a displayed path, a companion edge is also demoted. Restoring this edge alone will not return that path to Main.</span></div>}
          {card.queries.length === 0 ? <p className="empty-state">No registered query depends on this edge.</p> : <>
            {card.queries.slice(0, 4).map((query) => {
              const visible = query.paths.filter((path) => path.displayed_change);
              const hidden = query.paths.length - visible.length;
              return <div key={query.query_id} className="evidence-query">
                <h3>{query.question || query.query_id}</h3>
                {visible.map((path) => <div key={path.path_id} className="evidence-path">
                  <span>{path.edges.map((edge) => `${edge.subject} —${edge.predicate}→ ${edge.object}`).join("  ·  ")}</span>
                  <b>{path.before.surface} {path.before.rank ?? "—"} → {path.after.surface} {path.after.rank ?? "—"}
                    {path.now && shownAt(path.now) !== shownAt(path.after)
                      && <span className="evidence-now"> · now {shownAt(path.now)}</span>}</b>
                  {path.companion_demoted && <small className="evidence-hidden">Another edge on this path is also demoted; restoring this edge alone keeps the path out of Main.</small>}
                </div>)}
                {hidden > 0 && <small className="evidence-hidden">{hidden} more {hidden === 1 ? "path changes" : "paths change"} internal score without changing the displayed lists.</small>}
              </div>;
            })}
            {card.queries.length > 4 && <small className="evidence-hidden">+{card.queries.length - 4} more affected queries</small>}

          </>}
        </>}
      </article>
    </div>
  </section>;
}

function shownAt(position) {
  return position?.rank == null ? "not shown" : `${position.surface} ${position.rank}`;
}

function RevertControls({ card, revert, markWrong }) {
  const preview = revert.preview?.target_assertion_id === card.assertion_id ? revert.preview : null;
  const proof = revert.proof?.target_assertion_id === card.assertion_id ? revert.proof : null;
  if (proof) {
    return <ul className="proof-list" data-testid="operator-revert-proof">
      <li><span>Target restored to its pre-commit profile</span><strong>{proof.target_profile_exact ? "PASS" : "FAIL"}</strong></li>
      <li><span>All other profiles unchanged</span><strong>{proof.non_target_unchanged ? "PASS" : "FAIL"}</strong></li>
      <li><span>Applied result equals reviewed preview</span><strong>{proof.preview_commit_exact ? "PASS" : "FAIL"}</strong></li>
      <li><span>Registered queries whose displayed lists change</span><strong>{proof.displayed_query_changes ?? "—"}</strong></li>
      <li><span>Profiles a whole-snapshot rollback would reset</span><strong>{proof.whole_snapshot_collateral?.non_target_profiles_reset?.toLocaleString() ?? "—"}</strong></li>
    </ul>;
  }
  if (card.status === "active") return <p className="empty-state">This edge is active; nothing to revert.</p>;
  if (preview && revert.canCommit) {
    return <div className="revert-controls">
      <button type="button" className="button button--restore" data-testid="operator-commit-revert" disabled={revert.busy} onClick={() => revert.commit(card.assertion_id)}>Revert this edge only</button>
      <small>Preview verified against full recomputation. Only this edge changes.</small>
    </div>;
  }
  return <div className="revert-controls">
    <button type="button" className="button button--secondary" data-testid="operator-prepare-revert" disabled={revert.busy} onClick={async () => { if (await markWrong()) revert.prepare(card.assertion_id); }}>Validator is wrong: prepare revert</button>
  </div>;
}

function SampleCheck({ state, applied }) {
  const [sample, setSample] = useState(null);
  const [items, setItems] = useState([]);
  const [index, setIndex] = useState(0);
  const [estimate, setEstimate] = useState(null);
  const [error, setError] = useState(null);
  const canDraw = Boolean(state.policy_preview_open) && !applied && !sample;

  async function request(url, payload) {
    const response = await fetch(url, payload ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) } : { cache: "no-store" });
    const data = await response.json();
    if (!response.ok) throw new Error(data.reason || `${response.status}`);
    return data;
  }
  async function draw() {
    setError(null);
    try {
      const created = await request("/api/sample", { dataset: state.dataset, n: 20, seed: Math.floor(Math.random() * 1e9), stage: "preview" });
      const listed = await request(`/api/sample/${created.sample_id}/items`);
      setSample(created); setItems(listed.items); setIndex(0);
      setEstimate(await request(`/api/sample/${created.sample_id}/estimate`));
    } catch (err) { setError(err.message); }
  }
  async function judge(verdict) {
    const item = items[index];
    setError(null);
    try {
      const next = await request(`/api/sample/${sample.sample_id}/items/${encodeURIComponent(item.assertion_id)}/judgment`, { verdict });
      const updated = items.map((row, i) => i === index ? { ...row, verdict } : row);
      setItems(updated); setEstimate(next);
      const following = updated.findIndex((row, i) => i > index && !row.verdict);
      if (following >= 0) setIndex(following);
    } catch (err) { setError(err.message); }
  }
  const item = items[index];
  const interval = estimate?.wilson95;
  return <section className="review-panel" data-testid="sample-check">
    <div className="section-heading section-heading--compact">
      <div><span className="eyebrow">Sample check</span><h2>Before applying: how often is the validator right?</h2></div>
      {estimate && <Badge tone="primary">{estimate.judged} OF {estimate.n} JUDGED</Badge>}
    </div>
    {error && <div className="notice notice--error"><Icon name="alert"/><span>{error}</span></div>}
    {!sample ? <div className="revert-controls">
      <button type="button" className="button button--secondary" data-testid="draw-sample" disabled={!canDraw} onClick={draw}>Draw 20 candidate demotions</button>
      <small>{applied ? "The policy is applied; sample checks run before applying." : state.policy_preview_open ? "Judge each triple from its source passage alone. The validator's label and impact are hidden." : "Waiting for the verified preview…"}</small>
    </div> : <>
      {item && <article className="evidence-card" data-testid="sample-item">
        <span className="eyebrow">Item {index + 1} of {items.length} · read “S — R → O” as “the R of S is O”</span>
        <blockquote>“{item.source_text || "Source passage unavailable"}”</blockquote>
        <div className="relation-card"><span>{item.triple.subject}</span><strong>— {item.triple.predicate} →</strong><span>{item.triple.object}</span></div>
        <div className="revert-controls">
          <button type="button" className="button button--secondary" data-testid="sample-supported" aria-pressed={item.verdict === "VALIDATOR_WRONG"} onClick={() => judge("VALIDATOR_WRONG")}>The passage states it (validator wrong)</button>
          <button type="button" className="button button--secondary" data-testid="sample-unsupported" aria-pressed={item.verdict === "VALIDATOR_RIGHT"} onClick={() => judge("VALIDATOR_RIGHT")}>It does not (validator right)</button>
          <button type="button" className="button button--secondary" data-testid="sample-unsure" aria-pressed={item.verdict === "UNSURE"} onClick={() => judge("UNSURE")}>Unsure</button>
        </div>
        <div className="sample-strip">{items.map((row, i) => <button type="button" key={row.assertion_id} aria-pressed={i === index} title={row.verdict || "not judged"} onClick={() => setIndex(i)}>{row.verdict === "VALIDATOR_RIGHT" ? "✓" : row.verdict === "VALIDATOR_WRONG" ? "✗" : row.verdict === "UNSURE" ? "?" : i + 1}</button>)}</div>
      </article>}
      {estimate && <p className="rank-note" data-testid="sample-estimate">
        {estimate.judged ? <>Validator right on {estimate.validator_right} of {estimate.judged} judged: precision <b>{estimate.precision.toFixed(2)}</b>, 95% Wilson interval [{interval[0].toFixed(2)}, {interval[1].toFixed(2)}]</> : "No item judged yet"}
        {` · ${estimate.unsure} unsure · ${estimate.unjudged} not judged · sampled from ${estimate.population?.toLocaleString()} candidate demotions`}
      </p>}
    </>}
  </section>;
}

function OperatorView({ state, interactive, activeJob, message, busy, canApply, currentChanged, applyPolicy, startJob }) {
  const compensationPreview = state.latest?.compensation_preview;
  const compensationProof = state.latest?.compensation_commit?.compensation_proof;
  const revert = {
    busy,
    preview: compensationPreview,
    proof: compensationProof,
    canCommit: Boolean(state.actions?.can_commit_compensation),
    prepare: (assertionId) => startJob("/api/jobs/compensation/verify", { assertion_id: assertionId }),
    commit: (assertionId) => startJob("/api/jobs/compensation/commit", {
      transaction_id: compensationPreview.transaction_id,
      manifest_sha256: compensationPreview.manifest_sha256,
      query_result_sha256: compensationPreview.query_result_sha256,
      assertion_id: assertionId,
    }),
  };
  return <div className="app-shell" data-testid="operator-view">
    <header className="topbar">
      <a className="brand" href="#top"><span className="brand__mark"><Icon name="shield"/></span><span><strong>EdgeProbation</strong><small>Review validator decisions</small></span></a>
      <div className="topbar__status"><span className="status-dot"/>Operator mode · local · no external calls</div>
    </header>
    <main id="top" className="page">
      <Progress job={activeJob}/>
      {message && <div className={`notice notice--${message.tone}`} data-testid="notice"><Icon name={message.tone === "error" ? "alert" : "check"}/><span>{message.text}</span></div>}
      <section className="decision-card" data-testid="operator-policy">
        <div>
          <span className="eyebrow">Policy</span>
          <h2>{currentChanged ? `Policy ${state.current_policy.level} is applied.` : `Apply ${interactive?.to_policy?.level || "L1"}: demote triples the source does not support?`}</h2>
          <p>{interactive ? `${interactive.changed_assertion_count.toLocaleString()} assertions change state; ${interactive.affected_query_count.toLocaleString()} registered queries are touched.` : "Computing the preview…"} Assertions are never deleted. One policy commit per run.</p>
        </div>
        <button className="button button--primary" data-testid="commit-policy" disabled={!canApply || currentChanged} onClick={applyPolicy}><Icon name="commit"/>{currentChanged ? "Applied" : canApply ? "Apply reviewed change" : "Verifying…"}</button>
      </section>
      <SampleCheck state={state} applied={currentChanged}/>
      <ReviewQueue enabled={currentChanged} refreshKey={state.current_profiles_sha256 || state.audit_events.length} revert={revert}/>
      <section className="audit-panel">
        <div className="section-heading section-heading--compact"><div><span className="eyebrow">Audit</span><h2>Every apply and revert is appended, never overwritten.</h2></div><Badge tone="neutral">{state.audit_events.length} EVENTS</Badge></div>
        {state.audit_events.length ? <div className="audit-list">{state.audit_events.map((event, index) => <div key={event.event_id}><span>{String(index + 1).padStart(2, "0")}</span><strong>{event.action}</strong><small>{event.responsible_query_ids?.length || 0} registered queries</small><code>{shortHash(event.segment_sha256)}</code></div>)}</div> : <p className="empty-state">No change applied yet. Previews do not write audit events.</p>}
      </section>
    </main>
  </div>;
}

function BioREDirectView() {
  return <section className="bio-view" data-testid="bioredirect-view">
    <div className="bio-status">
      <div>
        <Badge tone="warning">두 번째 데이터셋 · 음성 결과 포함</Badge>
        <h2>Transaction은 작동했지만, 신호 품질은 기준에 못 미쳤습니다.</h2>
        <p>Gold를 제거한 prediction graph에서 P1/P2를 먼저 봉인한 뒤 133개 query signature로 정책 적용과 선택 복구를 실행했습니다. 복구 안전성은 통과했지만 P1 오류 탐지 정밀도는 0.4063으로 사전 기준 0.5025보다 낮았습니다.</p>
      </div>
      <div className="readiness"><strong>3 / 4</strong><span>BR-04~07 통과</span></div>
    </div>

    <ol className="bio-pipeline">
      <li className="is-done"><span><Icon name="check"/></span><div><strong>Gold 제거 입력</strong><small>{BIOREDIRECT.documents}문서 · {BIOREDIRECT.candidatePairs.toLocaleString()} candidate pairs</small></div></li>
      <li className="is-done"><span><Icon name="check"/></span><div><strong>Prediction graph</strong><small>{BIOREDIRECT.assertions.toLocaleString()} directed edges · {BIOREDIRECT.queries} graph queries</small></div></li>
      <li className="is-locked"><span><Icon name="alert"/></span><div><strong>P1/P2 신호 품질</strong><small>{BIOREDIRECT.p1Flagged}개 flag · 정밀도 {BIOREDIRECT.p1Precision.toFixed(4)} · BR-05 FAIL</small></div></li>
      <li className="is-done"><span><Icon name="check"/></span><div><strong>Preview · Apply · Restore</strong><small>133 queries · target/non-target 복구 BR-06 PASS</small></div></li>
    </ol>

    <div className="bio-grid">
      <article className="story-card">
        <span className="eyebrow">실제 오강등 transaction</span>
        <h2>정답 관계 하나가 강등되고 다시 복구됐습니다.</h2>
        <div className="bio-path">
          {BIOREDIRECT.path.map((edge, index) => <React.Fragment key={edge.predicate}>
            <div><strong>{edge.subject}</strong><span>{edge.predicate}</span><strong>{edge.object}</strong></div>
            {index === 0 && <Icon name="arrow"/>}
          </React.Fragment>)}
        </div>
        <div className="question-card"><span>사람이 읽는 질문으로 표현하면</span><h3>deferoxamine에서 methamphetamine을 거쳐 연결되는 대상은 무엇인가?</h3><small>이 문장은 graph signature를 설명용 template으로 표현한 것이며 자연어 QA 평가는 아닙니다.</small></div>
        <div className="result-banner"><Icon name="check"/><div><strong>{BIOREDIRECT.target.subject} —{BIOREDIRECT.target.predicate}→ {BIOREDIRECT.target.object}</strong><small>P1 UNSUPPORTED · held-out gold CORRECT · active → ranked_down → active</small></div></div>
      </article>
      <article className="story-card">
        <span className="eyebrow">통과와 실패를 분리한 결과</span>
        <h2>안전한 복구는 이식됐지만 신호는 일반화되지 않았습니다.</h2>
        <div className="bio-metrics">
          <Metric label="P1 자동 확정" value={BIOREDIRECT.p1Auto} detail={`${BIOREDIRECT.p1Deferred} deferred`}/>
          <Metric label="신호 정밀도" value={BIOREDIRECT.p1Precision.toFixed(4)} detail={`기준 ${BIOREDIRECT.p1Criterion.toFixed(4)} · FAIL`}/>
          <Metric label="Transaction workload" value={BIOREDIRECT.queries} detail={`${BIOREDIRECT.transactionPaths} paths`}/>
          <Metric label="선택 복구" value="PASS" detail={`${BIOREDIRECT.connectedFalseDemotions} connected false demotions`}/>
        </div>
        <div className="locked-action"><Icon name="lock"/><div><strong>기록된 lifecycle은 PASS지만 live 버튼은 잠겨 있습니다.</strong><small>BR-05가 실패했으므로 두 번째 benchmark 완료나 biomedical 신호 일반화를 주장하지 않습니다.</small></div></div>
      </article>
    </div>
  </section>;
}

// routes.js decides which app owns the path: the loop operator screens (PRD FR-018, FR-019) and HopMend are loaded
// lazily under their own prefixes; everything else is the v8 demo
const loadApp = APP_LOADERS[appForPath(window.location.pathname)];
if (loadApp) {
  loadApp().then(({ default: RoutedApp }) => createRoot(document.getElementById("root")).render(<RoutedApp/>));
} else {
  createRoot(document.getElementById("root")).render(<App/>);
}
