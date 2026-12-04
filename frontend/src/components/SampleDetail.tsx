import { Clock, Cpu, Scale, Wrench } from "lucide-react";

import type { Measurement, Mode } from "../api/types";
import type { SampleState } from "../state/store";
import { ErrorNotice } from "./ErrorNotice";
import { HypothesisGroups } from "./HypothesisGroups";
import { IdxBadge, PredictionChip, SampleStatusChip } from "./chips";
import { ConditionBreakdown } from "./ui/ConditionBreakdown";

interface Props {
  sample: SampleState;
  mode: Mode | null;
  measurement?: Measurement;
  selectedEvidenceId: string | null;
  onSelectEvidence: (id: string, trigger: HTMLButtonElement) => void;
}

export function SampleDetail({
  sample,
  mode,
  measurement,
  selectedEvidenceId,
  onSelectEvidence,
}: Props) {
  return (
    <div className="sample-detail">
      <header className="sample-detail__head">
        <div className="sample-detail__badges">
          <IdxBadge idx={sample.idx} />
          <SampleStatusChip status={sample.status} />
          <PredictionChip prediction={sample.prediction} />
        </div>

        {measurement !== undefined && (
          <div className="sample-detail__metrics" title="该样本的实验测量记录">
            <span className="metric-pill">
              <Cpu size={11} aria-hidden="true" />
              {measurement.model_calls ?? "—"} 轮模型
            </span>
            <span className="metric-pill">
              <Wrench size={11} aria-hidden="true" />
              {measurement.tool_calls ?? "—"} 次工具
            </span>
            {measurement.elapsed_seconds !== null && (
              <span className="metric-pill">
                <Clock size={11} aria-hidden="true" />
                {measurement.elapsed_seconds.toFixed(2)}s
              </span>
            )}
          </div>
        )}
      </header>

      <ConditionBreakdown conditions={sample.analysis.conditions} />

      {sample.status === "completed" && (
        <div className={`verdict verdict--${sample.prediction}`}>
          <h3 className="section-title">
            <Scale size={14} aria-hidden="true" />
            判定理由
          </h3>
          <p className="verdict__reason">{sample.reason}</p>
        </div>
      )}

      {sample.status === "failed" && (
        <div className="verdict verdict--failed">
          <ErrorNotice
            title="该样本执行失败"
            code={sample.failure?.code ?? "unknown_error"}
            message={sample.failure?.message ?? "分析未完成。"}
          />
          <p className="field__hint mt-2">
            失败不补成 <code>prediction=0</code>；下方保留失败前已到达的分析状态。
          </p>
        </div>
      )}

      {sample.status === "running" && (
        <p className="notice notice--info">
          分析进行中，以下内容随 <code>condition_update</code> 与仓库读取事件实时更新。
        </p>
      )}

      <HypothesisGroups
        sample={sample}
        mode={mode}
        selectedEvidenceId={selectedEvidenceId}
        onSelectEvidence={onSelectEvidence}
      />
    </div>
  );
}
