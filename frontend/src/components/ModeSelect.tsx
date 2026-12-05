import { MODES, MODE_LABELS, type Mode } from "../api/types";

const hints: Record<Mode, string> = {
  conditions: "按成立条件取证，逐项核对反证。",
  rag_context: "结合历史案例，自主读取当前仓库。",
  function_only: "仅读取待测函数，直接给出判定。",
};

export function ModeSelect({
  mode,
  onChange,
  disabled,
}: {
  mode: Mode;
  onChange: (mode: Mode) => void;
  disabled?: boolean;
}) {
  return (
    <div className="field">
      <label className="field__label" htmlFor="detect-mode">
        检测模式
      </label>
      <select
        id="detect-mode"
        value={mode}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value as Mode)}
      >
        {MODES.map((item) => (
          <option key={item} value={item}>
            {MODE_LABELS[item]}
          </option>
        ))}
      </select>
      <p className="field__hint">{hints[mode]}</p>
    </div>
  );
}
