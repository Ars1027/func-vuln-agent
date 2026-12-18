import { Moon, PanelLeftClose, PanelLeftOpen, Sun } from "lucide-react";
import { useState } from "react";
import type { Mode } from "./api/types";
import { FlightProfile } from "./components/FlightProfile";
import { InputPanel } from "./components/InputPanel";
import { ResultPanel } from "./components/ResultPanel";
import { TokenGauge } from "./components/TokenGauge";
import { ElapsedTime } from "./components/ui/ElapsedTime";
import { useElapsed } from "./hooks/useElapsed";
import { useSelectedSample } from "./hooks/useSelectedSample";
import { useTaskStream } from "./hooks/useTaskStream";
import { useTheme } from "./hooks/useTheme";
import { taskProgress, taskUsage } from "./state/store";

export default function App() {
  const [mode, setMode] = useState<Mode>("conditions");
  const [wide, setWide] = useState(false);
  const { theme, toggleTheme } = useTheme();
  const {
    state,
    loading,
    loadError,
    downloadError,
    startTask,
    reload,
    download,
    clearDownloadError,
  } = useTaskStream();
  const running = state.status === "queued" || state.status === "running";
  const elapsed = useElapsed(state.startedAt, running, state.finishedAt);
  const progress = taskProgress(state);
  const usage = taskUsage(state);
  const { selectedKey, setSelectedKey } = useSelectedSample(state);
  const selectedSample = selectedKey === null ? undefined : state.samples[selectedKey];
  return (
    <div className="console">
      <header className="mast">
        <div className="brand">
          <div className="seal" aria-hidden="true">
            <small>AUDIT</small>
            <b>FVA</b>
            <i>SYS</i>
          </div>
          <div>
            <div className="engraving">FVA &nbsp;/&nbsp; MISSION CONTROL</div>
            <h1>函数漏洞审计台</h1>
            <p>FUNCTION VULNERABILITY AGENT</p>
          </div>
        </div>
        <div className="livery" aria-hidden="true">
          <i />
          <i />
          <i />
          <i />
        </div>
        <div className="mast-actions">
          <button
            type="button"
            className="icon-btn"
            aria-expanded={!wide}
            onClick={() => setWide(!wide)}
          >
            {wide ? <PanelLeftOpen size={15} /> : <PanelLeftClose size={15} />}{" "}
            {wide ? "展开输入栏" : "宽屏审计"}
          </button>
          <button type="button" className="icon-btn" onClick={toggleTheme}>
            {theme === "light" ? <Moon size={15} /> : <Sun size={15} />}{" "}
            {theme === "light" ? "深色" : "浅色"}
          </button>
        </div>
      </header>
      <div className="mission-strip">
        <strong>
          <i className={running ? "lamp live" : "lamp"} />
          {state.taskId === null
            ? "工作台待命"
            : (
                {
                  idle: "工作台待命",
                  queued: "任务排队中",
                  running: "正在分析",
                  completed: "任务已完成",
                  failed: "任务失败",
                } as const
              )[state.status]}
        </strong>
        {state.taskId !== null ? (
          <>
            <span>
              已处理 {progress.completed + progress.failed} / {progress.total}
            </span>
            {state.status !== "idle" && <ElapsedTime ms={elapsed} running={running} />}
            <span>SEQ {state.seq}</span>
            <TokenGauge usage={usage} selectedSample={selectedSample} />
          </>
        ) : (
          <span>SYSTEM STANDBY</span>
        )}
        <span className="strip-end">单版本快照审计 &nbsp; / &nbsp; C · C++</span>
      </div>
      <FlightProfile key={state.taskId} hasTask={state.taskId !== null} sample={selectedSample} />
      <ResultPanel
        state={state}
        selectedKey={selectedKey}
        onSelectSample={setSelectedKey}
        loading={loading}
        loadError={loadError}
        downloadError={downloadError}
        onReload={reload}
        onDownload={download}
        onClearDownloadError={clearDownloadError}
        wide={wide}
        input={
          <InputPanel mode={mode} onModeChange={setMode} disabled={running} onStarted={startTask} />
        }
      />
      <footer className="plate-footer">
        <b>FVA</b>
        <span>函数漏洞检测智能体</span>
        <i />
        <span>LANGGRAPH &nbsp; / &nbsp; FASTAPI &nbsp; / &nbsp; SSE</span>
      </footer>
    </div>
  );
}
