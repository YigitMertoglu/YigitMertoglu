; GÖKVATAN istasyon kurulum programı: GOKVATAN-Kurulum-<sürüm>.exe (Inno Setup 6.7)
;
; Derleme: deploy\windows\build-exe.ps1 (Python çalışma ortamını, program dosyalarını, bağımlılık paketlerini ve
; görselleri exe_hazirla.py ile hazırlar, sonra bu betiği derler).
;
; Kurulum programı yalnızca bir taşıyıcıdır: Python çalışma ortamını "<kurulum>\python" klasörüne koyar, asıl
; kurulumu install-client.ps1 yapar (sürümlü yerleşim, yalnızca değişen dosyalar, izinler, kısayollar, Uygulamalar
; kaydı, otomatik güncelleme). Kaldırma Ayarlar > Uygulamalar listesindeki "GÖKVATAN" kaydından yapılır.
;
; Sessiz kurulum (toplu dağıtım):
;   GOKVATAN-Kurulum-5.5.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
;       [/SUNUCU=https://gv-sunucu.kurum.local:8790 /ANAHTARDOSYASI=C:\kurulum\OPS-01.anahtar]
;       [/KOKSERTIFIKA=C:\kurulum\kok.crt] [/OTOMATIKGUNCELLEME=1] [/MASAUSTU=0] [/ESKISURUM=1]
;   Anahtar komut satırında değil dosyada verilir (komut satırı kurulum günlüğüne yazılır).
;   Çıkış kodu 0: kuruldu; 10: program kurulamadı (ayrıntı: %ProgramData%\GOKVATAN\kurulum-gunlugu.txt).
;   Kurulum programının kendi günlüğü: /LOG=<dosya>

#ifndef AppVersion
  #error AppVersion tanımlanmalı (build-exe.ps1 verir)
#endif
#ifndef Payload
  #error Payload tanımlanmalı (exe_hazirla.py çıktı klasörü)
#endif
#ifndef PythonSurum
  #define PythonSurum ""
#endif
#ifndef OutDir
  #define OutDir "."
#endif

[Setup]
AppId={{898486D0-4BFF-444A-8890-D31B89D92E0E}
AppName=GÖKVATAN
AppVersion={#AppVersion}
AppVerName=GÖKVATAN {#AppVersion}
AppPublisher=Quinta Software Inc.
AppCopyright=© 2026 Quinta Software Inc.
VersionInfoVersion={#AppVersion}
VersionInfoProductName=GÖKVATAN
VersionInfoProductVersion={#AppVersion}
VersionInfoDescription=GÖKVATAN kurulum programı
DefaultDirName={autopf}\GOKVATAN
DisableProgramGroupPage=yes
DisableWelcomePage=no
UsePreviousAppDir=no
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; Kaldırma kaydını ve kaldırma betiğini install-client.ps1 yazar.
Uninstallable=no
CreateUninstallRegKey=no
CloseApplications=yes
RestartApplications=no
WizardStyle=modern dark
WizardImageFile={#Payload}\gorsel\sihirbaz-202.bmp,{#Payload}\gorsel\sihirbaz-269.bmp,{#Payload}\gorsel\sihirbaz-336.bmp,{#Payload}\gorsel\sihirbaz-430.bmp
WizardSmallImageFile={#Payload}\gorsel\kucuk-58.png,{#Payload}\gorsel\kucuk-87.png,{#Payload}\gorsel\kucuk-116.png
SetupIconFile={#Payload}\gorsel\gokvatan.ico
; Python sanal ortamı ve bağımlılıklar kurulumda oluşur: paketteki dosyaların dışında gereken yer.
ExtraDiskSpaceRequired=125829120
Compression=lzma2/max
SolidCompression=yes
OutputDir={#OutDir}
OutputBaseFilename=GOKVATAN-Kurulum-{#AppVersion}
ShowLanguageDialog=no
SetupLogging=yes

[Languages]
Name: "tr"; MessagesFile: "compiler:Languages\Turkish.isl"

[Messages]
SetupWindowTitle=%1 kurulumu
ButtonNext=&İleri >
ButtonBack=< &Geri
ButtonFinish=&Bitir
ClickNext=Devam etmek için İleri, çıkmak için İptal düğmesine tıklayın.
WelcomeLabel1=GÖKVATAN kurulumuna hoş geldiniz
SelectDirBrowseLabel=Devam etmek için İleri düğmesine tıklayın. Başka bir klasör seçmek için Göz at düğmesine tıklayın.
ReadyLabel2a=Kuruluma başlamak için Kur, seçimleri değiştirmek için Geri düğmesine tıklayın.
ReadyLabel2b=Kuruluma başlamak için Kur düğmesine tıklayın.
InstallingLabel=GÖKVATAN kuruluyor, lütfen bekleyin.
FinishedHeadingLabel=GÖKVATAN kuruldu
FinishedLabelNoIcons=GÖKVATAN bu bilgisayara kuruldu. Program Başlat menüsünden ve masaüstü kısayolundan açılır.
FinishedLabel=GÖKVATAN bu bilgisayara kuruldu. Program Başlat menüsünden ve masaüstü kısayolundan açılır.
ClickFinish=Kurulum sihirbazını kapatmak için Bitir düğmesine tıklayın.
ExitSetupMessage=Kurulum tamamlanmadı. Şimdi çıkarsanız GÖKVATAN kurulmaz.%n%nKurulum sihirbazından çıkılsın mı?

[InstallDelete]
; Paketteki Python değiştiyse eskisi önce silinir (eski sürümden dosya kalmaz)
Type: filesandordirs; Name: "{app}\python"; Check: PythonKurulmali

[Files]
; Python çalışma ortamı (aynı sürüm zaten kuruluysa dosyalara dokunulmaz)
Source: "{#Payload}\python\*"; DestDir: "{app}\python"; Flags: ignoreversion recursesubdirs createallsubdirs; Check: PythonKurulmali
; Program dosyaları ve bağımlılık paketleri geçici klasöre açılır; kurulum bitince silinir
Source: "{#Payload}\kaynak\*"; DestDir: "{tmp}\kaynak"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Payload}\wheels\*"; DestDir: "{tmp}\wheels"; Flags: ignoreversion

[Run]
Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: "-E -s ""{app}\baslat.pyw"""; WorkingDir: "{app}"; Description: "GÖKVATAN'ı şimdi başlat"; Flags: postinstall nowait skipifsilent runasoriginaluser; Check: KurulumBasarili

[Code]
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\GOKVATAN';
  TaskName = 'GOKVATAN Güncelleme';
  ThisVersion = '{#AppVersion}';
  NL = #13#10;
  NL2 = #13#10#13#10;
  AutoCaption = 'Merkezi sunucudan otomatik güncelle (açılışta ve her gece; yalnızca değişen dosyalar)';
  BundledPython = '{#PythonSurum}';

var
  ConnPage: TInputOptionWizardPage;
  ServerPage: TInputQueryWizardPage;
  CaPage: TInputFileWizardPage;
  OptPage: TInputOptionWizardPage;
  InstalledVersion, InstalledDir, ExistingUrl, LogFile, FailText: String;
  HasExistingServer, HadTask, HadDesktop, Failed, AutoEnabledBefore, PythonChecked, PythonNeeded: Boolean;

{ ---------------------------------------------------------------- yardımcılar }

function Quote(const S: String): String;
begin
  Result := '"' + S + '"';
end;

function YesNo(B: Boolean): String;
begin
  if B then Result := 'Evet' else Result := 'Hayır';
end;

function NextNumber(var S: String): Integer;
var
  P: Integer;
begin
  P := Pos('.', S);
  if P = 0 then begin
    Result := StrToIntDef(S, 0);
    S := '';
  end else begin
    Result := StrToIntDef(Copy(S, 1, P - 1), 0);
    S := Copy(S, P + 1, Length(S));
  end;
end;

{ -1: A < B, 0: eşit, 1: A > B }
function CompareVersion(A, B: String): Integer;
var
  I, X, Y: Integer;
begin
  Result := 0;
  for I := 1 to 4 do begin
    X := NextNumber(A);
    Y := NextNumber(B);
    if X <> Y then begin
      if X < Y then Result := -1 else Result := 1;
      Exit;
    end;
  end;
end;

{ Bilgisayar geneli istasyon ayarı merkezi sunucuya bağlıysa adresini döndürür. }
function ReadExistingServer(var Url: String): Boolean;
var
  Raw: AnsiString;
  Text: String;
  P: Integer;
begin
  Result := False;
  if not LoadStringFromFile(ExpandConstant('{commonappdata}\GOKVATAN\station.json'), Raw) then Exit;
  Text := String(Raw);
  if Pos('"server"', Text) = 0 then Exit;
  P := Pos('"url"', Text);
  if P = 0 then Exit;
  Text := Copy(Text, P + 5, Length(Text));
  P := Pos('"', Text);
  if P = 0 then Exit;
  Text := Copy(Text, P + 1, Length(Text));
  P := Pos('"', Text);
  if P = 0 then Exit;
  Url := Copy(Text, 1, P - 1);
  Result := Url <> '';
end;

function NewServer: Boolean;
begin
  Result := ConnPage.SelectedValueIndex = 1;
end;

function ServerMode: Boolean;
begin
  Result := HasExistingServer or NewServer;
end;

{ Aynı Python çalışma ortamı zaten kuruluysa dosyalarına dokunulmaz (güncellemede yalnızca program değişir). }
function PythonKurulmali: Boolean;
var
  Raw: AnsiString;
begin
  if not PythonChecked then begin
    PythonChecked := True;
    PythonNeeded := True;
    if (BundledPython <> '') and FileExists(ExpandConstant('{app}\python\python.exe')) and
       FileExists(ExpandConstant('{app}\python\DLLs\_tkinter.pyd')) and
       LoadStringFromFile(ExpandConstant('{app}\python\GOKVATAN-PYTHON.txt'), Raw) then
      PythonNeeded := Trim(String(Raw)) <> BundledPython;
    Log('Python çalışma ortamı kurulacak: ' + YesNo(PythonNeeded));
  end;
  Result := PythonNeeded;
end;

function KurulumBasarili: Boolean;
begin
  Result := not Failed;
end;

{ ---------------------------------------------------------------- başlangıç }

function InitializeSetup: Boolean;
var
  Code: Integer;
begin
  Result := True;
  if RegQueryStringValue(HKLM64, UninstallKey, 'DisplayVersion', InstalledVersion) then begin
    RegQueryStringValue(HKLM64, UninstallKey, 'InstallLocation', InstalledDir);
    if (CompareVersion(InstalledVersion, ThisVersion) > 0) and (ExpandConstant('{param:ESKISURUM|0}') <> '1') then
      Result := SuppressibleMsgBox('Bu bilgisayarda daha yeni bir sürüm (' + InstalledVersion + ') kurulu.' + NL2 +
        ThisVersion + ' sürümüne geri dönülsün mü?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES;
  end;
  HasExistingServer := ReadExistingServer(ExistingUrl);
  HadTask := Exec(ExpandConstant('{sys}\schtasks.exe'), '/Query /TN ' + Quote(TaskName), '', SW_HIDE,
    ewWaitUntilTerminated, Code) and (Code = 0);
  HadDesktop := FileExists(ExpandConstant('{commondesktop}\GOKVATAN.lnk'));
  LogFile := ExpandConstant('{commonappdata}\GOKVATAN\kurulum-gunlugu.txt');
end;

procedure InitializeWizard;
var
  KeyFile: String;
  Raw: AnsiString;
begin
  if InstalledDir <> '' then
    WizardForm.DirEdit.Text := InstalledDir;
  if InstalledVersion <> '' then
    WizardForm.WelcomeLabel2.Caption :=
      'Bu bilgisayarda GÖKVATAN ' + InstalledVersion + ' kurulu. Sihirbaz programı ' + ThisVersion +
      ' sürümüne güncelleyecek.' + NL2 +
      'Yalnızca değişen dosyalar kopyalanır; istasyon ayarı ve personel verileri korunur. Açık GÖKVATAN ' +
      'pencerelerini kapatmanız önerilir.' + NL2 + 'Devam etmek için İleri düğmesine tıklayın.'
  else
    WizardForm.WelcomeLabel2.Caption :=
      'Bu sihirbaz GÖKVATAN ' + ThisVersion + ' istasyon programını bilgisayarınıza kuracak.' + NL2 +
      'Python ve gerekli tüm bileşenler kurulum dosyasının içindedir; internet bağlantısı gerekmez.' +
      NL2 + 'Devam etmek için İleri düğmesine tıklayın.';

  ConnPage := CreateInputOptionPage(wpSelectDir, 'Bağlantı', 'Bu istasyon verileri nerede tutacak?',
    'Merkezi sunucuya bağlı istasyonlarda hesaplar, oturumlar ve kayıtlar sunucuda tutulur ve tüm istasyonlarda ' +
    'ortaktır. Bağımsız istasyonda veriler yalnızca bu bilgisayardadır.', True, False);
  if HasExistingServer then begin
    ConnPage.Add('Mevcut bağlantıyı koru (' + ExistingUrl + ')');
    ConnPage.Add('Başka bir merkezi sunucuya bağla');
  end else begin
    ConnPage.Add('Bağımsız: veriler bu bilgisayarda');
    ConnPage.Add('Merkezi sunucuya bağlı');
  end;
  ConnPage.SelectedValueIndex := 0;

  ServerPage := CreateInputQueryPage(ConnPage.ID, 'Merkezi sunucu', 'Sunucu adresi ve istasyon anahtarı',
    'İstasyon anahtarını sunucu yöneticisi verir. Adres ve anahtar bilgisayar geneli istasyon ayarına yazılır; ' +
    'bu ayarı yalnızca yöneticiler değiştirebilir.');
  ServerPage.Add('Sunucu adresi:', False);
  ServerPage.Add('İstasyon anahtarı:', True);
  ServerPage.Values[0] := 'https://';

  CaPage := CreateInputFilePage(ServerPage.ID, 'Kök sertifika', 'Kurumun kök sertifikası (isteğe bağlı)',
    'Sunucunun sertifikasını kurumun kendi sertifika makamı verdiyse kök sertifika dosyasını seçin. Boş ' +
    'bırakılırsa Windows sertifika deposu kullanılır.');
  CaPage.Add('Kök sertifika dosyası:', 'Sertifika dosyaları|*.crt;*.pem;*.cer|Tüm dosyalar|*.*', '.crt');

  OptPage := CreateInputOptionPage(CaPage.ID, 'Seçenekler', 'Kısayol ve güncelleme',
    'İstediğiniz seçenekleri işaretleyin.', False, False);
  OptPage.Add('Masaüstüne kısayol koy (tüm kullanıcılar)');
  OptPage.Add(AutoCaption);
  OptPage.Values[0] := (InstalledVersion = '') or HadDesktop;
  OptPage.Values[1] := HadTask or (InstalledVersion = '');
  AutoEnabledBefore := True;

  { Sessiz kurulum parametreleri }
  if ExpandConstant('{param:SUNUCU|}') <> '' then begin
    ConnPage.SelectedValueIndex := 1;
    ServerPage.Values[0] := ExpandConstant('{param:SUNUCU|}');
    KeyFile := ExpandConstant('{param:ANAHTARDOSYASI|}');
    if (KeyFile <> '') and LoadStringFromFile(KeyFile, Raw) then
      ServerPage.Values[1] := Trim(String(Raw));
    CaPage.Values[0] := ExpandConstant('{param:KOKSERTIFIKA|}');
  end;
  if ExpandConstant('{param:OTOMATIKGUNCELLEME|}') <> '' then
    OptPage.Values[1] := ExpandConstant('{param:OTOMATIKGUNCELLEME|}') = '1';
  if ExpandConstant('{param:MASAUSTU|}') <> '' then
    OptPage.Values[0] := ExpandConstant('{param:MASAUSTU|}') = '1';
end;

{ ---------------------------------------------------------------- sayfalar }

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if PageID = wpSelectDir then
    Result := InstalledDir <> ''           { güncellemede klasör değişmez }
  else if (PageID = ServerPage.ID) or (PageID = CaPage.ID) then
    Result := not NewServer;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = OptPage.ID then begin
    OptPage.CheckListBox.ItemEnabled[1] := ServerMode;
    if ServerMode then
      OptPage.CheckListBox.ItemCaption[1] := AutoCaption
    else
      OptPage.CheckListBox.ItemCaption[1] := 'Otomatik güncelleme (yalnızca merkezi sunucuya bağlı istasyonlarda)';
    if not ServerMode then
      OptPage.Values[1] := False
    else if not AutoEnabledBefore then
      OptPage.Values[1] := True;
    AutoEnabledBefore := ServerMode;
  end;
  if (CurPageID = wpFinished) and Failed then begin
    WizardForm.FinishedHeadingLabel.Caption := 'Kurulum tamamlanamadı';
    WizardForm.FinishedLabel.Caption := FailText;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Url, Key, Ca: String;
begin
  Result := True;
  if CurPageID = ServerPage.ID then begin
    Url := Trim(ServerPage.Values[0]);
    Key := Trim(ServerPage.Values[1]);
    if ((Pos('https://', Lowercase(Url)) <> 1) and (Pos('http://', Lowercase(Url)) <> 1)) or (Length(Url) < 12) then begin
      SuppressibleMsgBox('Sunucu adresini https:// ile başlayarak yazın (ör. https://gv-sunucu.kurum.local:8790).',
        mbError, MB_OK, IDOK);
      Result := False;
    end else if Length(Key) < 20 then begin
      SuppressibleMsgBox('İstasyon anahtarı eksik görünüyor. Anahtarı sunucu yöneticisinden alın.', mbError, MB_OK, IDOK);
      Result := False;
    end else if Pos('http://', Lowercase(Url)) = 1 then
      Result := SuppressibleMsgBox('Sunucu adresi şifrelenmemiş (http). Yalnızca kapalı test ağında kullanılmalıdır.' +
        NL2 + 'Devam edilsin mi?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDYES) = IDYES;
  end else if CurPageID = CaPage.ID then begin
    Ca := Trim(CaPage.Values[0]);
    if (Ca <> '') and not FileExists(Ca) then begin
      SuppressibleMsgBox('Kök sertifika dosyası bulunamadı: ' + Ca, mbError, MB_OK, IDOK);
      Result := False;
    end;
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo,
  MemoGroupInfo, MemoTasksInfo: String): String;
var
  Conn: String;
begin
  if HasExistingServer and not NewServer then
    Conn := 'Merkezi sunucu (mevcut ayar): ' + ExistingUrl
  else if NewServer then
    Conn := 'Merkezi sunucu: ' + Trim(ServerPage.Values[0])
  else
    Conn := 'Bağımsız (veriler bu bilgisayarda)';
  Result := 'Klasör:' + NewLine + Space + WizardDirValue + NewLine + NewLine;
  if InstalledVersion <> '' then
    Result := Result + 'İşlem:' + NewLine + Space + 'Güncelleme: ' + InstalledVersion + ' -> ' + ThisVersion +
      ' (yalnızca değişen dosyalar)' + NewLine + NewLine
  else
    Result := Result + 'İşlem:' + NewLine + Space + 'Yeni kurulum: ' + ThisVersion + NewLine + NewLine;
  Result := Result + 'Bağlantı:' + NewLine + Space + Conn + NewLine + NewLine;
  Result := Result + 'Seçenekler:' + NewLine +
    Space + 'Masaüstü kısayolu: ' + YesNo(OptPage.Values[0]) + NewLine +
    Space + 'Otomatik güncelleme: ' + YesNo(OptPage.Values[1] and ServerMode);
end;

{ ---------------------------------------------------------------- kurulum }

procedure RunInstallScript;
var
  Params, Ca, Missing: String;
  Code: Integer;
begin
  WizardForm.StatusLabel.Caption := 'GÖKVATAN kuruluyor: Python ortamı, program dosyaları, kısayollar ve ayarlar.';
  WizardForm.FilenameLabel.Caption := 'Bu adım birkaç dakika sürebilir.';
  WizardForm.ProgressGauge.Style := npbstMarquee;
  ForceDirectories(ExtractFileDir(LogFile));

  Params := '-NoProfile -ExecutionPolicy Bypass -File ' + Quote(ExpandConstant('{tmp}\kaynak\deploy\windows\install-client.ps1')) +
    ' -InstallDir ' + Quote(WizardDirValue) +
    ' -Python ' + Quote(WizardDirValue + '\python\python.exe') +
    ' -Wheels ' + Quote(ExpandConstant('{tmp}\wheels'));
  if NewServer then begin
    Params := Params + ' -Server ' + Quote(Trim(ServerPage.Values[0])) + ' -Key ' + Quote(Trim(ServerPage.Values[1]));
    Ca := Trim(CaPage.Values[0]);
    if Ca <> '' then
      Params := Params + ' -Ca ' + Quote(Ca);
  end;
  if OptPage.Values[1] and ServerMode then
    Params := Params + ' -AutoUpdate';
  if not OptPage.Values[0] then
    Params := Params + ' -NoDesktopShortcut';

  if not Exec(ExpandConstant('{cmd}'),
      '/S /C "' + Quote(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe')) + ' ' + Params +
      ' > ' + Quote(LogFile) + ' 2>&1"',
      ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, Code) then
    Code := -1;
  WizardForm.ProgressGauge.Style := npbstNormal;
  Log('install-client.ps1 çıkış kodu: ' + IntToStr(Code));
  if Code = 0 then begin
    { Çıkış kodu 0 olsa da sonuç ayrıca denetlenir: etkin sürüm bilgisi, başlatıcı ve sanal ortam yerinde olmalı. }
    Missing := '';
    if not FileExists(WizardDirValue + '\guncel.json') then Missing := Missing + ' guncel.json';
    if not FileExists(WizardDirValue + '\baslat.pyw') then Missing := Missing + ' baslat.pyw';
    if not FileExists(WizardDirValue + '\venv\Scripts\pythonw.exe') then Missing := Missing + ' venv\Scripts\pythonw.exe';
    if Missing <> '' then begin
      Log('Kurulumdan sonra eksik:' + Missing);
      Code := 11;
    end;
  end;
  if Code <> 0 then begin
    Failed := True;
    FailText := 'Program kurulamadı (kod ' + IntToStr(Code) + '). Daha önce kurulu bir sürüm varsa o sürüm ' +
      'çalışmaya devam eder.' + NL2 + 'Ayrıntılar: ' + LogFile;
    SuppressibleMsgBox(FailText, mbCriticalError, MB_OK, IDOK);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    RunInstallScript;
end;

function GetCustomSetupExitCode: Integer;
begin
  if Failed then Result := 10 else Result := 0;
end;
