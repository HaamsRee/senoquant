const
  ButtonClickMessage = $00F5;
  VisiblePopup = $90000000;
  NoActivateToolWindow = $08000080;

var
  VisibleProbe: HWND;
  ClickPhase: Integer;

function IsWindowEnabled(Window: HWND): Integer;
  external 'IsWindowEnabled@user32.dll stdcall';
function CreateWindowEx(ExtendedStyle: Cardinal; const ClassName, Title: String;
  Style: Cardinal; X, Y, Width, Height: Integer; Parent, Menu, Instance, Param: Cardinal): HWND;
  external 'CreateWindowExW@user32.dll stdcall';
function DestroyWindow(Window: HWND): Integer;
  external 'DestroyWindow@user32.dll stdcall';
function SetTimer(Window: HWND; TimerID, Interval: Cardinal; Callback: Longint): Cardinal;
  external 'SetTimer@user32.dll stdcall';
function KillTimer(Window: HWND; TimerID: Cardinal): Integer;
  external 'KillTimer@user32.dll stdcall';

procedure CheckDetailsClick(Window: HWND; MessageID, TimerID, TickCount: Cardinal);
begin
  { The worker cannot finish until this callback observes both clicks. }
  if not WorkerRunning or (Pos('Waiting for details clicks', ProgressMemo.Text) = 0) then
    exit;
  if (IsWindowEnabled(VisibleProbe) = 0) or (IsWindowEnabled(DetailsButton.Handle) = 0) then
    exit;
  case ClickPhase of
    0: begin
      ClickPhase := 1;
      PostMessage(DetailsButton.Handle, ButtonClickMessage, 0, 0);
    end;
    1: if ProgressMemo.Visible and (DetailsButton.Caption = 'Hide details') then begin
      ClickPhase := 2;
      PostMessage(DetailsButton.Handle, ButtonClickMessage, 0, 0);
    end;
    2: if (not ProgressMemo.Visible) and (DetailsButton.Caption = 'Show details') then begin
      KillTimer(Window, TimerID);
      DestroyWindow(VisibleProbe);
      SaveStringToFile(ExpandConstant('{app}\details-verified'), 'ok', False);
    end;
  end;
end;

procedure StartDetailsTest;
begin
  { Inno's blocking wait only disables visible windows. A zero-sized popup
    detects that without showing a wizard on the test machine's desktop. }
  VisibleProbe := CreateWindowEx(NoActivateToolWindow, 'STATIC', '', VisiblePopup,
    0, 0, 0, 0, 0, 0, 0, 0);
  if (VisibleProbe = 0) or (SetTimer(0, 0, 50, CreateCallback(@CheckDetailsClick)) = 0) then
    RaiseException('Could not start the details click test.');
end;

<event('InitializeWizard')>
procedure RegisterSetupDetailsTest;
begin
  if GetEnv('SENOQUANT_TEST_DETAILS') <> '1' then
    exit;
  AddProgressDetails(WizardForm.InstallingPage, WizardForm.ProgressGauge);
  StartDetailsTest;
end;

<event('InitializeUninstallProgressForm')>
procedure RegisterRemovalDetailsTest;
begin
  if GetEnv('SENOQUANT_TEST_DETAILS') <> '1' then
    exit;
  AddProgressDetails(UninstallProgressForm.InstallingPage, UninstallProgressForm.ProgressBar);
  StartDetailsTest;
end;
