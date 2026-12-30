/**
 * Fails to compile if an answer of the server differs from what the page expects. Run by `scripts/api_types.py`.
 */
import type { components } from '../../../web/sdk/src/api.gen.ts';
import type * as aero from '../../../web/sdk/src/aero/types.ts';
import type * as labels from '../../../web/sdk/src/flightLabels/types.ts';
import type * as plugins from '../../../web/sdk/src/plugin/types.ts';
import type * as page from '../../../web/sdk/src/types.ts';

type Server = components['schemas'];

type Fits<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
/** Also the same names: a missing optional field would fit otherwise. */
type Same<A, B> = Fits<A, B> extends true ? Fits<keyof A, keyof B> : false;

const same = <_ extends true>(): void => undefined;

same<Same<Server['SourceInfo'], page.SourceInfo>>();
same<Same<Server['DatasetSummary'], page.DatasetSummary>>();
same<Same<Server['ChunkInfo'], page.ChunkInfo>>();
same<Same<Server['DatasetDetail'], page.DatasetDetail>>();
same<Same<Server['ResolvedScale'], page.ResolvedScale>>();
same<Same<Server['TrackRule'], page.TrackRule>>();
same<Same<Server['TrackStyle'], page.ResolvedStyle['tracks']>>();
same<Same<Server['ResolvedStyle'], page.ResolvedStyle>>();
same<Same<Server['StyleProblem'], page.StyleProblem>>();
same<Same<Server['StyleAnswer'], page.StyleAnswer>>();
same<Same<Server['LastOpened'], page.LastOpened>>();
same<Same<Server['LastView'], page.LastView>>();

same<Same<Server['RecurringTime'], page.RecurringTime>>();

same<Same<Server['AnalysisInfo'], plugins.AnalysisInfo>>();
same<Same<Server['AttributesInfo'], plugins.AttributesInfo>>();
same<Same<Server['PluginInfo'], plugins.PluginInfo>>();
same<Same<Server['PluginProblem'], plugins.PluginProblem>>();
same<Same<Server['PluginsAnswer'], plugins.PluginsAnswer>>();
same<Same<Server['AnalysisScope'], plugins.AnalysisScope>>();
same<Same<Server['AnalysisRequest'], plugins.AnalysisRequest>>();
same<Same<Server['Job'], plugins.Job>>();
same<Same<Server['ColumnInfo'], plugins.ColumnInfo>>();
same<Same<Server['TableInfo'], plugins.TableInfo>>();
same<Same<Server['ResultInfo'], plugins.ResultInfo>>();
same<Same<Server['ExportRequest'], plugins.ExportRequest>>();
same<Same<Server['ExportPreview'], plugins.ExportPreview>>();
same<Same<Server['FolderAnswer'], plugins.FolderAnswer>>();
same<Same<Server['ImportRequest'], plugins.ImportRequest>>();
same<Same<Server['InspectionAnswer'], plugins.InspectionAnswer>>();
same<Same<Server['ImportSettings'], plugins.ImportSettings>>();
same<Same<Server['SourcesAnswer'], plugins.SourcesAnswer>>();
same<Same<Server['RecordingSource'], plugins.RecordingSource>>();
same<Same<Server['KeyInfo'], plugins.SourceKey>>();
same<Same<Server['EstimateRequest'], plugins.EstimateRequest>>();
same<Same<Server['SourceEstimate'], plugins.SourceEstimate>>();
same<Same<Server['DownloadRequest'], plugins.DownloadRequest>>();

same<Same<Server['AeroSourceInfo'], aero.AeroSourceInfo>>();
same<Same<Server['AeroSetInfo'], aero.AeroSetInfo>>();
same<Same<Server['AeroAnswer'], aero.AeroAnswer>>();
same<Same<Server['AeroIssue'], aero.AeroIssue>>();
same<Same<Server['AeroInspectRequest'], aero.AeroInspectRequest>>();
same<Same<Server['AeroInspection'], aero.AeroInspection>>();
same<Same<Server['AeroSetFields'], aero.AeroSetFields>>();
same<Same<Server['AeroImportRequest'], aero.AeroImportRequest>>();

same<Same<Server['LabelsAnswer'], labels.LabelsAnswer>>();
same<Same<Server['LabelSetInfo'], labels.LabelSetInfo>>();
same<Same<Server['LabelColumnInfo'], labels.LabelColumnInfo>>();
same<Same<Server['LabelValueInfo'], labels.LabelValueInfo>>();
same<Same<Server['NewLabelColumn'], labels.NewLabelColumn>>();
same<Same<Server['ChangedLabelColumn'], labels.ChangedLabelColumn>>();
same<Same<Server['NewLabel'], labels.NewLabel>>();
same<Same<Server['LabelRow'], labels.LabelRow>>();
same<Same<Server['LabelChange'], labels.LabelChange>>();
same<Same<Server['LabelEntry'], labels.LabelEntry>>();
same<Same<Server['FlightLabels'], labels.LabelsOfFlight>>();
same<Same<Server['LabelSummary'], labels.LabelSummary>>();
