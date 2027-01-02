// What a run shows under the button that started it: while it runs, each stage in plain words with its state (a
// criterion's stages named with the criterion when the project has several),
// the batch count during the ray tracing, the elapsed time and Cancel; once it ended, how it ended (a failure with a Details
// fold and a link to the setting it names, "Cancelled.") and the warnings it reported, listed or, in the Criteria step's pinned bar,
// folded behind one line ("2 warnings"); a carving update also says which criteria it carved. A notice of the run loop shows for three seconds: "Results are up to date" when the
// service had nothing to run, "A run is in progress" for a press during a run.
import { useEffect, useId, useState } from "react";
import { messages } from "../messages";
import { presentedSettingOf, replacingSettingOf, VIEW_FEATURES_SETTING } from "../settings_form/presentation";
import { formatNumber } from "../format_numbers";
import { criterionOfKey, SIMULATE_STAGE, stageDisplayName, stageOfKey, type RunLoop, type RunOrigin, type RunRecord, type RunState } from "./run_state";
import { shownLabelOf } from "../settings_form/SettingsStep";
import { issueTextOf, viewFeatureFailureOf } from "./issue_text";
import "../theme/panels.css";

/**
 * Goes to a setting a failed run or a warning names; *criterion*: the criterion whose settings the run found it in, null when it named none;
 * *feature*: for the view features, the name of the one the run is about.
 */
export type GoToSetting = (settingName: string, criterion?: string | null, feature?: string) => void;

/** Whether a setting the run names is its criterion's own: a criterion key, or the picks of view features. */
const isOfCriterion = (name: string, criterionKeys?: ReadonlySet<string>) => name === VIEW_FEATURES_SETTING || (criterionKeys?.has(name) ?? true);

/** Goes to a setting; the feature goes along only when there is one. */
const goTo = (go: GoToSetting, setting: string, criterion: string | null, feature?: string) => (feature === undefined ? go(setting, criterion) : go(setting, criterion, feature));

const ELAPSED_TICK_MILLISECONDS = 100;
const STAGE_CHAIN_ERROR = "StageChainError";

/** Seconds since the run started, counted on while it runs. */
function useElapsedSeconds(state: RunState): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (state.endedAt !== null) return;
    const timer = setInterval(() => setNow(Date.now()), ELAPSED_TICK_MILLISECONDS);
    return () => clearInterval(timer);
  }, [state.endedAt]);
  return Math.max(0, ((state.endedAt ?? now) - state.startedAt) / 1000);
}

/** "6.4 s". */
export function secondsText(seconds: number): string {
  return formatNumber(seconds, messages.units.seconds, 1);
}

/** The name of a criterion's stage in the list: "Daylight on windows: Carving" with several criteria, "Carving" with one. */
function stageLabel(key: string, criterionNameOf: (id: string) => string | null): string {
  const criterion = criterionOfKey(key);
  const stageName = stageDisplayName(stageOfKey(key));
  const criterionName = criterion === null ? null : criterionNameOf(criterion);
  return criterionName === null ? stageName : messages.criterionStage(criterionName, stageName);
}

interface StageListProps {
  state: RunState;
  onCancel: () => void;
  criterionNameOf: (id: string) => string | null;
  studyNameOf: (id: string) => string | null;
}

function StageList({ state, onCancel, criterionNameOf, studyNameOf }: StageListProps) {
  const elapsedSeconds = useElapsedSeconds(state);
  // A simulation's one stage is named by the study the engine is running, once its progress has named one.
  const studyName = state.study == null ? null : studyNameOf(state.study);
  return (
    <div className="run-progress-stages">
      <ol aria-label={messages.runProgress}>
        {state.order.map((key) => {
          const progress = state.stages[key];
          // A stage that counts its parts draws a bar: the ray tracing (its batches, also said) and the massing (its steps compared)
          const counted = progress.state === "running" && progress.total > 1;
          const stage = stageOfKey(key);
          // The carving stage reports its progress in thousandths, so it is said as a share, not as batches: for a view criterion two traces
          // of the sight lines (the first half and the second half of the thousandths), for a weighted criterion the curve of its performance
          // and then the cutoffs read to keep the performance required.
          const isShare = counted && stage === "thresholding";
          const isRayTracing = counted && stage !== "massing" && !isShare;
          return (
            <li key={key} className={`run-stage run-stage-${progress.state}`}>
              <span className="run-stage-name">{stageOfKey(key) === SIMULATE_STAGE && studyName !== null ? studyName : stageLabel(key, criterionNameOf)}</span>
              <span className="run-stage-state">{isShare ? messages.carvingPercentDone(progress.done, progress.total) : isRayTracing ? messages.rayBatches(progress.done, progress.total) : messages.stageStates[progress.state]}</span>
              {counted && <progress className="run-stage-bar" value={progress.done} max={progress.total} aria-label={stageLabel(key, criterionNameOf)} />}
            </li>
          );
        })}
      </ol>
      <div className="run-progress-footer">
        <span className="run-progress-elapsed">{messages.elapsedTime(secondsText(elapsedSeconds))}</span>
        <button type="button" className="secondary-button" onClick={onCancel}>{messages.cancelRun}</button>
      </div>
    </div>
  );
}

/** What a run's end is said with: the shown mode, the link to a setting, the criterion shown and the criteria's names. */
interface EndedRunContext {
  mode: string;
  onGoToSetting: GoToSetting;
  shownCriterionId?: string;
  criterionNames?: Readonly<Record<string, string>>;
  criterionModes?: Readonly<Record<string, string>>;
  criterionKeys?: ReadonlySet<string>;
  studyNames?: Readonly<Record<string, string>>;
}

/** The mode of the criterion a run names, which says how its settings are called and which one a link leads to; the shown mode without one. */
function modeOfCriterion(criterion: string | null, { mode, shownCriterionId, criterionModes }: Pick<EndedRunContext, "mode" | "shownCriterionId" | "criterionModes">): string {
  return criterion === null || criterion === shownCriterionId ? mode : criterionModes?.[criterion] ?? mode;
}

function RunFailure({ record, mode: shownMode, onGoToSetting, shownCriterionId, criterionNames, criterionModes, criterionKeys }: EndedRunContext & { record: RunRecord }) {
  const failure = record.state.failure!;
  if (failure.error_type === STAGE_CHAIN_ERROR) return <p className="run-outcome run-outcome-error">{messages.resultsOutOfDate}</p>;
  const criterion = failure.criterion ?? null;
  const mode = modeOfCriterion(criterion, { mode: shownMode, shownCriterionId, criterionModes });
  const settingOf = (field: string | null) => {
    if (field === null || field === VIEW_FEATURES_SETTING) return field;
    const setting = presentedSettingOf(field);
    return setting === null ? null : replacingSettingOf(setting, mode);
  };
  const namedSettings = [...new Set(failure.field_errors.map((fieldError) => settingOf(fieldError.field)).filter((name): name is string => name !== null))];
  // The settings of a criterion other than the one shown are said with its name, so they are not taken for the shown one's; a
  // shared setting (not a criterion key) is the project's, and is said without it.
  const isCriterionSetting = (name: string) => isOfCriterion(name, criterionKeys);
  // The sentences about the criterion's features are the app's own, and are said at once: the refusal's, and the stop of a run whose
  // feature is too small.
  const featureSentences = failure.field_errors.filter((fieldError) => fieldError.field === VIEW_FEATURES_SETTING).map((fieldError) => fieldError.message);
  const stopped = viewFeatureFailureOf(failure);
  if (stopped !== null) featureSentences.push(stopped.text);
  const aboutCriterion = namedSettings.length === 0 || namedSettings.some(isCriterionSetting);
  const otherName = criterion !== null && criterion !== shownCriterionId && aboutCriterion ? criterionNames?.[criterion] ?? null : null;
  return (
    <div className="run-outcome run-outcome-error">
      <p>{otherName === null ? messages.runFailed : messages.runFailedForCriterion(otherName)}</p>
      {featureSentences.map((sentence) => <p key={sentence}>{sentence}</p>)}
      {[...new Set([...namedSettings, ...(stopped === null || stopped.setting === null ? [] : [stopped.setting])])].map((name) => {
        const label = shownLabelOf(name, mode);
        const ofCriterion = isCriterionSetting(name);
        return (
          <button key={name} type="button" className="link-button" onClick={() => goTo(onGoToSetting, name, ofCriterion ? criterion : null, name === VIEW_FEATURES_SETTING ? stopped?.feature : undefined)}>
            {otherName === null || !ofCriterion ? messages.goToSetting(label) : messages.goToSettingOf(label, otherName)}
          </button>
        );
      })}
      <details className="run-failure-details">
        <summary>{messages.details}</summary>
        <p>{messages.errorType(failure.error_type)}</p>
        <p className="run-failure-message">{failure.message}</p>
        {failure.field_errors.map((fieldError, index) => (
          <p key={index} className="run-failure-message">{fieldError.field === null ? fieldError.message : `${fieldError.field}: ${fieldError.message}`}</p>
        ))}
      </details>
    </div>
  );
}

function RunEnded({ finishedNote, ...props }: EndedRunContext & { record: RunRecord; finishedNote?: string | null }) {
  const { record } = props;
  if (record.refusal !== null) return <p className="run-outcome run-outcome-error">{record.refusal}</p>;
  switch (record.state.final) {
    case "failed":
      return <RunFailure {...props} />;
    case "cancelled":
      return <p className="run-outcome">{messages.runCancelled}</p>;
    case "connection_lost":
      return <p className="run-outcome run-outcome-error">{messages.runConnectionLost}</p>;
    default:
      return finishedNote == null ? null : <p className="run-outcome">{finishedNote}</p>;
  }
}

// The warnings whose engine wording names something the app does not offer (a view region's "starts at" distance): the fold gives the
// app's words for them too.
const WORDING_THE_APP_REPLACES: ReadonlySet<string> = new Set(["view_below_horizon_without_ground"]);

/**
 * The warnings a run reported, in plain words (issueTextOf), each with a link to the setting that changes it, and the engine's
 * own wording in a fold: listed under a title, or folded behind a toggle that says how many.
 */
function RunIssues({ issues, folded, mode, onGoToSetting, shownCriterionId, criterionNames, criterionModes, criterionKeys, studyNames }:
                     EndedRunContext & { issues: RunState["issues"]; folded: boolean }) {
  const listId = useId();
  const [open, setOpen] = useState(false);
  const modeOf = (issue: RunState["issues"][number]) => modeOfCriterion(issue.criterion ?? null, { mode, shownCriterionId, criterionModes });
  const texts = issues.map((issue) => issueTextOf(issue, (name) => shownLabelOf(name, modeOf(issue)), modeOf(issue)));
  // The engine's wording is folded under the list when the app said any warning in other words.
  const isReworded = texts.some(({ text }, index) => text !== issues[index].message);
  const list = (
    <>
      <ul id={listId}>
        {issues.map((issue, index) => {
          const { text, setting, feature } = texts[index];
          const criterion = issue.criterion ?? null;
          const ofCriterion = setting !== null && isOfCriterion(setting, criterionKeys);
          // A warning of a criterion other than the one shown says its name, so its setting is not taken for the shown one's.
          // Each criterion reads the shared settings (stage null), so a warning about one of them names no criterion.
          const aboutSharedSetting = issue.stage === null && setting !== null && !ofCriterion;
          const otherName = criterion !== null && criterion !== shownCriterionId && !aboutSharedSetting ? criterionNames?.[criterion] ?? null : null;
          // A simulation's warning says its study, as the progress does: one run can simulate several studies.
          const studyName = issue.study == null ? null : studyNames?.[issue.study] ?? null;
          const said = otherName !== null ? messages.issueOfCriterion(otherName, text) : studyName !== null ? messages.issueOfStudy(studyName, text) : text;
          return (
            <li key={index}>
              {said}
              {setting !== null && (
                <>
                  {" "}
                  <button type="button" className="link-button" onClick={() => goTo(onGoToSetting, setting, ofCriterion ? criterion : null, feature)}>
                    {otherName === null || !ofCriterion ? messages.goToSetting(shownLabelOf(setting, modeOf(issue))) : messages.goToSettingOf(shownLabelOf(setting, modeOf(issue)), otherName)}
                  </button>
                </>
              )}
            </li>
          );
        })}
      </ul>
      {isReworded && (
        <details className="run-failure-details">
          <summary>{messages.engineWarnings}</summary>
          {issues.map((issue, index) => (
            <p key={index} className="run-failure-message">{WORDING_THE_APP_REPLACES.has(issue.code ?? "") ? texts[index].text : issue.message}</p>
          ))}
        </details>
      )}
    </>
  );
  if (!folded) {
    return (
      <div className="run-issues">
        <p className="run-issues-title">{messages.warningsTitle}</p>
        {list}
      </div>
    );
  }
  return (
    <div className="run-issues">
      <button type="button" className="link-button run-issues-toggle" aria-expanded={open} aria-controls={open ? listId : undefined}
              onClick={() => setOpen((shown) => !shown)}>
        {messages.warningCount(issues.length)}
      </button>
      {open && list}
    </div>
  );
}

interface RunProgressProps {
  runs: Pick<RunLoop, "current" | "notice" | "cancel">;
  project: string;
  origin: RunOrigin;
  mode: string;
  /** Opens the step that holds a setting a failed run names (selecting the criterion the run named) and moves the focus to it. */
  onGoToSetting: GoToSetting;
  /** The criterion whose panel is shown: a failure of another criterion's settings is said with that one's name. */
  shownCriterionId?: string;
  /** The settings that belong to a criterion: a failure on any other setting (a shared one) names no criterion; absent: every one does. */
  criterionKeys?: ReadonlySet<string>;
  /**
   * The names of the criteria, by id, which label each criterion's stages; absent with one criterion, whose stages keep their
   * names alone.
   */
  criterionNames?: Readonly<Record<string, string>>;
  /** The modes of the criteria, by id: a failure or a warning of another criterion than the one shown names its settings as that one does. */
  criterionModes?: Readonly<Record<string, string>>;
  /** The warnings fold behind one line, so a bar that holds the progress stays short; absent: they are listed. */
  foldWarnings?: boolean;
  /** The names of the studies, by id: a simulation's progress names the study being run. */
  studyNames?: Readonly<Record<string, string>>;
  /** What a run of this origin that finished is said with; absent or null: nothing. */
  finishedNote?: string | null;
}

export function RunProgress({ runs, project, origin, mode, onGoToSetting, criterionNames, criterionModes, shownCriterionId, criterionKeys, foldWarnings = false,
                              studyNames, finishedNote }: RunProgressProps) {
  const record = runs.current;
  const isThisButton = record !== null && record.project === project && record.origin === origin;
  const notice = runs.notice !== null && runs.notice.project === project && runs.notice.origin === origin ? runs.notice.message : null;
  if (!isThisButton && notice === null) return null;
  return (
    <div className="run-progress" role="status">
      {notice !== null && <p className="run-outcome">{notice}</p>}
      {isThisButton && notice === null && (
        <>
          {record.state.final === null && record.refusal === null
            ? <StageList state={record.state} onCancel={runs.cancel} criterionNameOf={(id) => criterionNames?.[id] ?? null}
                         studyNameOf={(id) => studyNames?.[id] ?? null} />
            : <RunEnded record={record} mode={mode} onGoToSetting={onGoToSetting} shownCriterionId={shownCriterionId} criterionNames={criterionNames}
                        criterionModes={criterionModes} criterionKeys={criterionKeys} finishedNote={finishedNote} />}
          {record.state.issues.length > 0 && <RunIssues key={record.serial} issues={record.state.issues} folded={foldWarnings} mode={mode}
                                                                 onGoToSetting={onGoToSetting} shownCriterionId={shownCriterionId}
                                                                 criterionNames={criterionNames} criterionModes={criterionModes} criterionKeys={criterionKeys} studyNames={studyNames} />}
        </>
      )}
    </div>
  );
}
