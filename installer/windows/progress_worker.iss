const
  CreateNoWindow = $08000000;
  StartfUseStdHandles = $00000100;
  HandleFlagInherit = 1;
  GenericRead = $80000000;
  FileShareReadWrite = 3;
  OpenExisting = 3;
  InvalidHandle = $FFFFFFFF;
  WaitObject0 = 0;
  WaitFailed = $FFFFFFFF;
  AllInput = $04FF;
  RemoveMessage = 1;
  QuitMessage = $0012;
  BrokenPipe = 109;

type
  { Inno Setup 6.7 runs as a 32-bit process, including in 64-bit install mode. }
  TWorkerStartupInfo = record
    Size, Reserved, Desktop, Title: Cardinal;
    X, Y, XSize, YSize, XCountChars, YCountChars, FillAttribute, Flags: Cardinal;
    ShowWindow, ReservedSize: Word;
    ReservedBytes, StdInput, StdOutput, StdError: Cardinal;
  end;

  TWorkerProcessInfo = record
    Process, Thread, ProcessID, ThreadID: Cardinal;
  end;

  TWorkerMessage = record
    Window: HWND;
    MessageID, WParam, LParam, Time, X, Y, PrivateData: Cardinal;
  end;

procedure WorkerOutput(const Line: String); forward;

function CreatePipe(var ReadHandle, WriteHandle: Cardinal; Attributes: Cardinal;
  Size: Cardinal): Integer;
  external 'CreatePipe@kernel32.dll stdcall';
function CreateFile(const Name: String; Access, Share, Attributes, Creation, Flags,
  Template: Cardinal): Cardinal;
  external 'CreateFileW@kernel32.dll stdcall';
function SetHandleInformation(Handle, Mask, Flags: Cardinal): Integer;
  external 'SetHandleInformation@kernel32.dll stdcall';
function CloseHandle(Handle: Cardinal): Integer;
  external 'CloseHandle@kernel32.dll stdcall';
function CreateProcess(const Exe, CommandLine: String; ProcessAttributes, ThreadAttributes: Cardinal;
  Inherit: Integer; Flags, Environment: Cardinal; const WorkingDir: String;
  var Startup: TWorkerStartupInfo; var Info: TWorkerProcessInfo): Integer;
  external 'CreateProcessW@kernel32.dll stdcall';
function GetExitCodeProcess(Process: Cardinal; var ExitCode: Cardinal): Integer;
  external 'GetExitCodeProcess@kernel32.dll stdcall';
function PeekNamedPipe(Pipe, Buffer, Size, BytesRead: Cardinal;
  var Available: Cardinal; BytesLeft: Cardinal): Integer;
  external 'PeekNamedPipe@kernel32.dll stdcall';
function ReadFile(Handle: Cardinal; Buffer: AnsiString; Size: Cardinal;
  var BytesRead: Cardinal; Overlapped: Cardinal): Integer;
  external 'ReadFile@kernel32.dll stdcall';

function MsgWaitForMultipleObjects(Count: Cardinal; var Process: Cardinal; WaitAll: Integer;
  Timeout, WakeMask: Cardinal): Cardinal;
  external 'MsgWaitForMultipleObjects@user32.dll stdcall';
function PeekMessage(var Msg: TWorkerMessage; Window: HWND; First, Last, Flags: Cardinal): Integer;
  external 'PeekMessageW@user32.dll stdcall';
function IsDialogMessage(Window: HWND; var Msg: TWorkerMessage): Integer;
  external 'IsDialogMessageW@user32.dll stdcall';
function TranslateMessage(var Msg: TWorkerMessage): Integer;
  external 'TranslateMessage@user32.dll stdcall';
function DispatchMessage(var Msg: TWorkerMessage): Integer;
  external 'DispatchMessageW@user32.dll stdcall';
procedure PostQuitMessage(ExitCode: Integer);
  external 'PostQuitMessage@user32.dll stdcall';

procedure WorkerSystemError(const Operation: String);
begin
  RaiseException(Operation + ' failed. ' + SysErrorMessage(DLLGetLastError));
end;

procedure DispatchWorkerMessages(Window: HWND; var QuitPending: Boolean; var QuitCode: Integer);
var
  Msg: TWorkerMessage;
  Count: Integer;
begin
  { Bound each batch so paint and input cannot starve the output pipe. }
  for Count := 1 to 64 do begin
    if PeekMessage(Msg, 0, 0, 0, RemoveMessage) = 0 then
      exit;
    if Msg.MessageID = QuitMessage then begin
      QuitPending := True;
      QuitCode := Integer(Msg.WParam);
    end else if (Window = 0) or (IsDialogMessage(Window, Msg) = 0) then begin
      TranslateMessage(Msg);
      DispatchMessage(Msg);
    end;
  end;
end;

function ReadWorkerOutput(Pipe: Cardinal; var Pending: AnsiString): Boolean;
var
  Chunk, Line: AnsiString;
  Available, BytesRead, ErrorCode: Cardinal;
  Index, Start: Integer;
begin
  Result := False;
  if PeekNamedPipe(Pipe, 0, 0, 0, Available, 0) = 0 then begin
    ErrorCode := DLLGetLastError;
    if ErrorCode <> BrokenPipe then
      WorkerOutput('Could not read PowerShell output. ' + SysErrorMessage(ErrorCode));
    exit;
  end;
  if Available = 0 then
    exit;
  if Available > 4096 then
    Available := 4096;
  SetLength(Chunk, Available);
  if ReadFile(Pipe, Chunk, Available, BytesRead, 0) = 0 then begin
    WorkerOutput('Could not read PowerShell output. ' + SysErrorMessage(DLLGetLastError));
    exit;
  end;

  SetLength(Chunk, BytesRead);
  Pending := Pending + Chunk;
  Start := 1;
  for Index := 1 to Length(Pending) do begin
    if Pending[Index] = #10 then begin
      Line := Copy(Pending, Start, Index - Start);
      if (Length(Line) > 0) and (Line[Length(Line)] = #13) then
        SetLength(Line, Length(Line) - 1);
      OemToCharBuff(Line);
      WorkerOutput(String(Line));
      Start := Index + 1;
    end;
  end;
  Delete(Pending, 1, Start - 1);
  Result := BytesRead > 0;
end;

function WaitForWorker(Process, OutputPipe: Cardinal; Window: HWND): Integer;
var
  WaitResult, ExitCode, Timeout: Cardinal;
  Pending: AnsiString;
  QuitPending: Boolean;
  QuitCode: Integer;
begin
  QuitPending := False;
  QuitCode := 0;
  try
    repeat
      DispatchWorkerMessages(Window, QuitPending, QuitCode);
      Timeout := 50;
      if ReadWorkerOutput(OutputPipe, Pending) then
        Timeout := 0;
      WaitResult := MsgWaitForMultipleObjects(1, Process, 0, Timeout, AllInput);
      if WaitResult = WaitFailed then
        WorkerSystemError('Waiting for PowerShell');
    until WaitResult = WaitObject0;

    while ReadWorkerOutput(OutputPipe, Pending) do begin
      DispatchWorkerMessages(Window, QuitPending, QuitCode);
    end;
    if Pending <> '' then begin
      OemToCharBuff(Pending);
      WorkerOutput(String(Pending));
    end;
    if GetExitCodeProcess(Process, ExitCode) = 0 then
      WorkerSystemError('Reading the PowerShell exit code');
    Result := Integer(ExitCode);
  finally
    if QuitPending then
      PostQuitMessage(QuitCode);
  end;
end;

function RunProgressProcess(const Exe, Params, WorkingDir: String; Window: HWND): Integer;
var
  OutputPipe, ChildOutput, ChildInput: Cardinal;
  Startup: TWorkerStartupInfo;
  Info: TWorkerProcessInfo;
  CommandLine: String;
begin
  if CreatePipe(OutputPipe, ChildOutput, 0, 0) = 0 then
    WorkerSystemError('Creating the PowerShell output pipe');
  ChildInput := InvalidHandle;
  try
    ChildInput := CreateFile('NUL', GenericRead, FileShareReadWrite, 0, OpenExisting, 0, 0);
    if ChildInput = InvalidHandle then
      WorkerSystemError('Opening PowerShell input');
    if SetHandleInformation(ChildInput, HandleFlagInherit, HandleFlagInherit) = 0 then
      WorkerSystemError('Preparing PowerShell input');
    if SetHandleInformation(ChildOutput, HandleFlagInherit, HandleFlagInherit) = 0 then
      WorkerSystemError('Preparing PowerShell output');

    Startup.Size := SizeOf(Startup);
    Startup.Flags := StartfUseStdHandles;
    Startup.StdInput := ChildInput;
    Startup.StdOutput := ChildOutput;
    Startup.StdError := ChildOutput;
    { CreateProcessW may write to its command-line buffer. }
    CommandLine := AddQuotes(Exe) + ' ' + Params;
    if CreateProcess(Exe, CommandLine, 0, 0, 1, CreateNoWindow, 0, WorkingDir, Startup, Info) = 0 then
      WorkerSystemError('Starting PowerShell');
    CloseHandle(Info.Thread);
    CloseHandle(ChildInput);
    ChildInput := InvalidHandle;
    CloseHandle(ChildOutput);
    ChildOutput := 0;
    try
      Result := WaitForWorker(Info.Process, OutputPipe, Window);
    finally
      CloseHandle(Info.Process);
    end;
  finally
    if ChildInput <> InvalidHandle then
      CloseHandle(ChildInput);
    if ChildOutput <> 0 then
      CloseHandle(ChildOutput);
    CloseHandle(OutputPipe);
  end;
end;
