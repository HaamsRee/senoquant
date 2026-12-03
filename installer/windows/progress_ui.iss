#include "progress_worker.iss"

const
  StagePrefix = '[SenoQuant stage] ';
  SetupIncompleteExitCode = 70;
  AppStillRunningExitCode = 20;
  DisplayLogLines = 250;

var
  ProgressMemo: TNewMemo;
  DetailsButton, SetupLogButton, SetupLaunchButton: TNewButton;
  SetupProgressPage: TOutputMarqueeProgressWizardPage;
  ProgressLogPath: String;
  WritesProgressLog, WorkerRunning, RuntimeReady: Boolean;

procedure SetProgressStage(const Stage: String);
begin
  if IsUninstaller then begin
    if not UninstallSilent then
      UninstallProgressForm.StatusLabel.Caption := Stage;
  end else if not WizardSilent then
    SetupProgressPage.SetText(Stage, 'This may take several minutes.');
end;

procedure ScrollToLatest;
begin
  ProgressMemo.SelStart := Length(ProgressMemo.Text);
  SendMessage(ProgressMemo.Handle, $00B7, 0, 0);  { EM_SCROLLCARET }
end;

procedure WorkerOutput(const Line: String);
var
  Lines: TArrayOfString;
  FollowOutput: Boolean;
begin
  Log(Line);
  if WritesProgressLog then begin
    SetArrayLength(Lines, 1);
    Lines[0] := Line;
    WritesProgressLog := SaveStringsToUTF8File(ProgressLogPath, Lines, True);
    if not WritesProgressLog then
      Log('Could not continue writing ' + ProgressLogPath);
  end;
  if Pos(StagePrefix, Line) = 1 then
    SetProgressStage(Copy(Line, Length(StagePrefix) + 1, Length(Line)));
  if ProgressMemo <> nil then begin
    FollowOutput := not ProgressMemo.Focused or (ProgressMemo.SelStart = Length(ProgressMemo.Text));
    if ProgressMemo.Lines.Count >= DisplayLogLines then
      ProgressMemo.Lines.Delete(0);
    ProgressMemo.Lines.Append(Line);
    if FollowOutput and ProgressMemo.Visible then
      ScrollToLatest;
  end;
end;

procedure BeginProgress(const Operation, Stage: String);
begin
  ProgressLogPath := ExpandConstant('{%TEMP}\SenoQuant-' + Operation + '-') +
    GetDateTimeString('yyyymmdd-hhnnss', '-', ':') + '-' + IntToStr(Random(1000000)) + '.log';
  WritesProgressLog := True;
  Log('SenoQuant ' + Operation + ' details: ' + ProgressLogPath);
  WorkerOutput(StagePrefix + Stage);
end;

procedure ToggleDetails(Sender: TObject);
begin
  ProgressMemo.Visible := not ProgressMemo.Visible;
  if ProgressMemo.Visible then begin
    DetailsButton.Caption := 'Hide details';
    ScrollToLatest;
  end else
    DetailsButton.Caption := 'Show details';
end;

procedure AddProgressDetails(Parent: TWinControl; Gauge: TNewProgressBar);
var
  Top: Integer;
begin
  Top := Gauge.Top + Gauge.Height + ScaleY(10);
  DetailsButton := TNewButton.Create(Parent);
  DetailsButton.Parent := Parent;
  DetailsButton.SetBounds(Gauge.Left, Top, ScaleX(100), ScaleY(24));
  DetailsButton.Caption := 'Show details';
  DetailsButton.OnClick := @ToggleDetails;

  ProgressMemo := TNewMemo.Create(Parent);
  ProgressMemo.Parent := Parent;
  Top := Top + DetailsButton.Height + ScaleY(8);
  ProgressMemo.SetBounds(Gauge.Left, Top, Gauge.Width, Parent.ClientHeight - Top - ScaleY(8));
  ProgressMemo.Anchors := [akLeft, akTop, akRight, akBottom];
  ProgressMemo.ReadOnly := True;
  ProgressMemo.ScrollBars := ssBoth;
  ProgressMemo.WordWrap := False;
  ProgressMemo.Visible := False;
end;

function RunWorker(const ScriptName, Arguments: String): Integer;
var
  AppDir, ScriptPath, Params, PowerShell: String;
  Window: HWND;
begin
  Result := -1;
  AppDir := ExpandConstant('{app}');
  ScriptPath := AppDir + '\' + ScriptName;
  if not FileExists(ScriptPath) then begin
    WorkerOutput('Could not find ' + ScriptPath);
    exit;
  end;
  Params := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + ScriptPath +
    '" -AppDir "' + AppDir + '" ' + Arguments;
  if Is64BitInstallMode then
    PowerShell := ExpandConstant('{sysnative}\WindowsPowerShell\v1.0\powershell.exe')
  else
    PowerShell := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  Window := 0;
  if IsUninstaller then begin
    if not UninstallSilent then
      Window := UninstallProgressForm.Handle;
  end else if not WizardSilent then
    Window := WizardForm.Handle;

  WorkerRunning := True;
  try
    try
      { Inno Setup's blocking ExecAndLogOutput disables the entire form. }
      Result := RunProgressProcess(PowerShell, Params, AppDir, Window);
      WorkerOutput(ScriptName + ' exited with code ' + IntToStr(Result) + '.');
    except
      WorkerOutput('Could not run ' + ScriptName + '. ' + GetExceptionMessage);
    end;
  finally
    WorkerRunning := False;
  end;
end;

procedure OpenProgressLog(Sender: TObject);
var
  ErrorCode: Integer;
begin
  if not ShellExec('open', ProgressLogPath, '', '', SW_SHOWNORMAL, ewNoWait, ErrorCode) then
    MsgBox('Could not open the log. ' + ProgressLogPath + #13#10 + SysErrorMessage(ErrorCode), mbError, MB_OK);
end;

procedure LaunchSenoQuant(Sender: TObject);
var
  ErrorCode: Integer;
begin
  if not RuntimeReady then
    exit;
  if ShellExec('open', ExpandConstant('{app}\launch_senoquant.bat'), '', ExpandConstant('{app}'),
    SW_SHOWMINNOACTIVE, ewNoWait, ErrorCode) then
    SetupLaunchButton.Enabled := False
  else
    MsgBox('SenoQuant could not start. ' + SysErrorMessage(ErrorCode), mbError, MB_OK);
end;

procedure InitializeWizard;
begin
  if WizardSilent then
    exit;
  SetupProgressPage := CreateOutputMarqueeProgressPage('Setting up SenoQuant',
    'Setup will verify the runtime before SenoQuant is ready to launch.');
  AddProgressDetails(SetupProgressPage.Surface, SetupProgressPage.ProgressBar);

  SetupLogButton := TNewButton.Create(WizardForm);
  SetupLogButton.Parent := WizardForm;
  SetupLogButton.SetBounds(ScaleX(12), WizardForm.NextButton.Top, ScaleX(86), WizardForm.NextButton.Height);
  SetupLogButton.Anchors := [akLeft, akBottom];
  SetupLogButton.Caption := 'Open log';
  SetupLogButton.OnClick := @OpenProgressLog;
  SetupLogButton.Visible := False;

  SetupLaunchButton := TNewButton.Create(WizardForm);
  SetupLaunchButton.Parent := WizardForm;
  SetupLaunchButton.SetBounds(SetupLogButton.Left + SetupLogButton.Width + ScaleX(8),
    SetupLogButton.Top, ScaleX(122), SetupLogButton.Height);
  SetupLaunchButton.Anchors := [akLeft, akBottom];
  SetupLaunchButton.Caption := 'Launch SenoQuant';
  SetupLaunchButton.OnClick := @LaunchSenoQuant;
  SetupLaunchButton.Visible := False;
end;

procedure CurStepChanged(Step: TSetupStep);
begin
  if Step <> ssPostInstall then
    exit;
  if not WizardSilent then begin
    SetupProgressPage.Show;
    SetupProgressPage.Animate;
  end;
  try
    BeginProgress('setup', 'Preparing the runtime...');
    RuntimeReady := RunWorker('post_install.ps1', '') = 0;
    if RuntimeReady and not FileExists(ExpandConstant('{app}\runtime\active')) then begin
      RuntimeReady := False;
      WorkerOutput('Setup did not leave a verified active runtime.');
    end;
    if not RuntimeReady then
      WorkerOutput('SenoQuant setup incomplete. See the setup log for details.');
  finally
    if not WizardSilent then
      SetupProgressPage.Hide;
  end;
end;

procedure CancelButtonClick(PageID: Integer; var Cancel, Confirm: Boolean);
begin
  if WorkerRunning then begin
    Cancel := False;
    Confirm := False;
  end;
end;

procedure CurPageChanged(PageID: Integer);
begin
  if WizardSilent then
    exit;
  SetupLogButton.Visible := (PageID = wpFinished) and FileExists(ProgressLogPath);
  SetupLaunchButton.Visible := (PageID = wpFinished) and RuntimeReady;
  if (PageID = wpFinished) and not RuntimeReady then begin
    WizardForm.FinishedHeadingLabel.Caption := 'SenoQuant setup incomplete';
    WizardForm.FinishedLabel.Caption := 'The application files were copied, but the runtime could not be verified.' + #13#10#13#10 +
      'Open the setup log for details. Run the installer again to retry.';
    WizardForm.AdjustLabelHeight(WizardForm.FinishedLabel);
  end;
end;

function GetCustomSetupExitCode(): Integer;
begin
  if RuntimeReady then Result := 0 else Result := SetupIncompleteExitCode;
end;

procedure InitializeUninstallProgressForm;
begin
  if not UninstallSilent then
    AddProgressDetails(UninstallProgressForm.InstallingPage, UninstallProgressForm.ProgressBar);
end;

procedure AbortRemoval(const Explanation: String);
begin
  WorkerOutput('Removal incomplete. ' + Explanation);
  if not UninstallSilent then begin
    UninstallProgressForm.ProgressBar.Style := npbstNormal;
    UninstallProgressForm.ProgressBar.State := npbsError;
    SetProgressStage('Removal incomplete');
    if FileExists(ProgressLogPath) then begin
      if TaskDialogMsgBox('Removal incomplete', Explanation, mbError, MB_YESNO, ['Open log', 'Close'], 0) = IDYES then
        OpenProgressLog(nil);
    end else
      MsgBox('Removal incomplete. ' + Explanation, mbError, MB_OK);
  end;
  Abort;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  ExitCode: Integer;
begin
  if Step <> usUninstall then
    exit;
  if not UninstallSilent then begin
    UninstallProgressForm.ProgressBar.Style := npbstMarquee;
    UninstallProgressForm.CancelButton.Enabled := False;
  end;
  BeginProgress('removal', 'Checking for running SenoQuant processes...');
  if FileExists(ExpandConstant('{app}\uninstall.ps1')) then begin
    ExitCode := RunWorker('uninstall.ps1', '-CheckOnly');
    if ExitCode = AppStillRunningExitCode then
      AbortRemoval('SenoQuant is still running. Close it and retry removal.');
    if ExitCode <> 0 then
      AbortRemoval('The runtime could not be checked safely. Open the log for details.');

    WorkerOutput(StagePrefix + 'Removing the runtime and model cache...');
    ExitCode := RunWorker('uninstall.ps1', '');
    if ExitCode = AppStillRunningExitCode then
      AbortRemoval('SenoQuant is still running. Close it and retry removal.');
    if ExitCode <> 0 then
      AbortRemoval('Runtime cleanup failed. The app files are still installed. Open the log, then retry removal.');
  end else if DirExists(ExpandConstant('{app}\env')) or
    FileExists(ExpandConstant('{app}\runtime\.senoquant-managed-runtime')) then
      AbortRemoval('The cleanup script is missing. Run the installer to repair it, then retry removal.');

  WorkerOutput(StagePrefix + 'Removing app files...');
  if not UninstallSilent then
    UninstallProgressForm.ProgressBar.Style := npbstNormal;
end;
