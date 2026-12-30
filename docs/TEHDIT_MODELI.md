# GÖKVATAN — Tehdit modeli

Sürüm 5.5 itibarıyla geçerlidir. Yöntem: **STRIDE**, `docs/MIMARI.md` bölüm 5'teki güven
sınırları (G1–G9) üzerinde. Her tehdit için karşı önlem (kod), onu doğrulayan test ve kalan risk verilmiştir.
Kapsam sivil havacılık yazılımıdır.

STRIDE: **S** kimlik sahteciliği · **T** kurcalama · **R** inkâr · **I** bilgi sızması · **D** hizmet dışı
bırakma · **E** yetki yükseltme.

Test başvuruları `tests/dosya.py::test_adi` biçimindedir; `tests/test_traceability.py` bu belgede geçen her test
adının gerçekten var olduğunu otomatik testte denetler. `CI:` ile başlayanlar `.github/scripts/` altındaki,
gerçek makinelerde çalışan kurulum denetimleridir.

## Varlıklar

| Varlık | Neden değerli |
|---|---|
| Personel PIN'leri ve oturum jetonları | Personel adına işlem yapmayı sağlar |
| Denetim ve operasyon kayıtları (zincirli) | Olay sonrası inceleme ve sorumluluk için kanıt |
| Emniyet bildirimleri (anonim olabilir) | Bildirenin korunması emniyet kültürünün temelidir |
| Hesaplar, roller, erişim politikası | Kimin ne yapabileceğini belirler |
| İstasyon anahtarları | Sunucuya hangi bilgisayarın bağlanabileceğini belirler |
| Sunucu gizlileri (veritabanı parolası, TLS anahtarı, SMTP parolası) | Tüm verilere veya kimliğe erişim |
| Program dosyaları | Değiştirilirse uyarılar, kayıtlar ve hesaplar güvenilmez olur |
| Haritadaki trafik görüntüsü | Personel çatışma, acil durum ve saha uyarılarına göre hareket eder |

## G1 — Personel ↔ istasyon programı

| No | STRIDE | Tehdit | Karşı önlem | Doğrulama | Kalan risk |
|---|---|---|---|---|---|
| G1-1 | T | Personel program dosyalarını değiştirir (uyarıyı kapatma, kaydı atlama) | Salt okunur kurulum (`deploy/*/install-client.*`); program bütünlük taban çizgisi (`cockpit_ai/integrity.py`); girişte program özeti bildirimi ve sunucuda `enforce` (`client_guard.py`, `server/clientcheck.py`) | `tests/test_client_guard.py::test_tampered_client_reported_then_enforced`, `tests/test_security.py::test_integrity_baseline_detects_changes`, CI: `windows-kurulum.ps1` (izinler), `linux-kurulum.sh` | Yerel yönetici her denetimi aşabilir. Program özeti istemcinin kendi bildirimidir: değiştirilmiş bir istemci beklenen özeti bildirebilir; bu bir **işarettir, kanıt değildir**. Asıl önlem, yetkinin sunucuda olması ve işletim sistemi uygulama denetimidir (`docs/ISTEMCI_KORUMASI.md`) |
| G1-2 | T, E | Ortam değişkeniyle (PYTHONPATH, sitecustomize, kullanıcı site klasörü) koda müdahale | Kısayollar `pythonw -E -s` ile başlatır; ortam işaretleri girişte bildirilir | `tests/test_client_guard.py::test_tamper_signs`, `tests/test_client_guard.py::test_python_e_flag_silences_env_signs` | Yönetici yetkisi olmayan personel için düşük |
| G1-3 | S, T | İstasyon ayarı değiştirilip sahte sunucuya yönlendirilir (PIN toplama) | Bilgisayar geneli istasyon ayarı yalnızca yöneticiye yazılabilir, kullanıcı ayarına üstün gelir, bozuksa program açılmaz; TLS kök sertifikası ayarda sabittir | `tests/test_client_guard.py::test_machine_wide_station_config`, CI: `windows-kurulum.ps1` (station.json izinleri) | Bilgisayar geneli ayar kurulmamışsa kullanıcı ayarı kullanılır; kurumsal kurulumda betik kullanılmalı |
| G1-4 | I | Personel yetkisi olmayan kayıtları görür | Okuma kapsamı sunucuda (`server/rules.py`: tümü / kendi / hiç) | `tests/test_server.py::test_read_scope_own_vs_all`, `tests/test_security.py::test_only_admin_reads_all_comms`, `tests/test_sms.py::test_submit_validation_and_visibility` | — |
| G1-5 | E | Arayüz atlatılarak yetkisiz işlem yapılır | Tüm yetki denetimleri sunucuda (`require`, `rules`); arayüzdeki gizleme yalnızca kolaylık | `tests/test_server.py::test_documents_guarded_on_server`, `tests/test_server.py::test_role_change_applies_immediately`, `tests/test_cockpit_ai.py::test_rbac_least_privilege`, `tests/test_security.py::test_admin_has_every_permission_and_roles_are_known` | — |
| G1-6 | I | Çevrimdışı giriş doğrulayıcısı istasyon diskinden alınıp çevrimdışı kaba kuvvetle PIN bulunur | Doğrulayıcı PBKDF2-HMAC-SHA256 (200 000 tur, rastgele tuz), yalnızca o istasyonda son girişten sonra politikadaki süre kadar geçerli; rol değişince / hesap kapatılınca silinir; politika ile kapatılabilir (`offline_login_hours = 0`) | `tests/test_server.py::test_offline_login_and_unlock`, `tests/test_server.py::test_offline_login_disabled_by_policy`, `tests/test_server.py::test_old_cache_with_pin_hashes_is_sanitized` | **6 haneli PIN çevrimdışı saatler içinde bulunabilir.** Dosya kullanıcı profilindedir: personel başına ayrı işletim sistemi hesabı şarttır. Ortak işletim sistemi hesabı kullanılan istasyonlarda çevrimdışı giriş kapatılmalı (`offline_login_hours = 0`) |
| G1-7 | R | Personel yaptığı işlemi inkâr eder | Zincirli denetim kaydı; `by` ve `station` sunucuda yazılır | `tests/test_server.py::test_records_cannot_be_forged`, `tests/test_cockpit_ai.py::test_audit_chain_detects_tampering` | PIN paylaşılırsa kayıt kişiyi değil PIN'i kanıtlar; kurum kuralı gerekir |

## G2 — İstasyon ↔ ağ ↔ sunucu

| No | STRIDE | Tehdit | Karşı önlem | Doğrulama | Kalan risk |
|---|---|---|---|---|---|
| G2-1 | S | Tanımsız bilgisayar istasyon gibi bağlanır | 32 baytlık rastgele istasyon anahtarı, veritabanında özetle; ağ adresi başına geçersiz anahtar sınırı | `tests/test_server.py::test_health_and_bad_station_key`, `tests/test_server.py::test_address_and_station_key_rate_limit` | İstasyon anahtarı o istasyonun kullanıcılarınca okunabilir (program kullanıcı olarak çalışır); anahtar kişiyi değil bilgisayarı tanıtır, personel işlemleri ayrıca PIN / jeton ister |
| G2-2 | S | Çevrimiçi PIN tahmini | Hesap kilidi sunucuda; istasyon ve ağ adresi başına hız sınırı (429 + Retry-After); zayıf PIN reddi | `tests/test_server.py::test_lockout_is_server_side`, `tests/test_server.py::test_station_login_rate_limit`, `tests/test_cockpit_ai.py::test_weak_pins_rejected`, `tests/test_cockpit_ai.py::test_lockout_after_failed_attempts` | Hız sınırı sayaçları süreç belleğindedir: yeniden başlatmada sıfırlanır, çok süreçli kurulumda paylaşılmaz. Hesap kilidi, bir hesabı geçici olarak kilitletmek için kötüye kullanılabilir (süreli kilit, yönetici açabilir) |
| G2-3 | S | Ele geçirilen oturum jetonu kullanılır | Jeton istasyona bağlı (anahtar da gerekir), veritabanında özetle; oturum uzaktan sonlandırılabilir; azami oturum süresi; **jetonun kendi azami ömrü** (5.3) | `tests/test_server.py::test_token_bound_to_station`, `tests/test_server.py::test_session_open_heartbeat_revoke`, `tests/test_server.py::test_token_expires_even_without_session`, `tests/test_server.py::test_token_reuse_after_logout_or_account_removal`, `tests/test_server.py::test_disabled_account_loses_access`, `tests/test_security.py::test_session_expiry` | Aynı istasyonda, süre içinde, jeton ve anahtar birlikte çalınırsa kullanılabilir (bellekten okuma yerel yönetici gerektirir) |
| G2-4 | T | Başka personel adına kayıt veya zincir alanlarını göndererek sahte kayıt | Sunucu `prev`, `hash`, `by`, `station` alanlarını yok sayar, kendisi yazar; zincir başı kilitlenerek eklenir | `tests/test_server.py::test_records_cannot_be_forged`, `tests/test_server.py::test_station_only_and_login_required`, `tests/test_server.py::test_concurrent_appends_keep_chain` | — |
| G2-5 | T | İki istasyonun eşzamanlı değişikliği birbirini ezer | Sürüm numaralı belgeler; uyuşmazlıkta 409 / `Conflict`; `update()` yeniden okur | `tests/test_server.py::test_document_version_conflict` | — |
| G2-6 | I | Ağ dinlenerek PIN ve jeton ele geçirilir | TLS (kurumun kök sertifikası ayarda); TLS kapalıysa sunucu açılışta uyarır, *Sunucu durumu* sekmesi kırmızı gösterir, istasyon ayarında http için onay istenir | CI: `linux-kurulum.sh` (TLS ile oturum), `tests/test_server.py::test_admin_status_shows_blocks_and_requires_permission` (TLS uyarısı) | TLS zorunlu değildir (kapalı test ağı için); üretimde açılmalı |
| G2-7 | I | Hesap belgesinden PIN özeti veya personel e-postaları sızar | Hesap belgesi istemciye PIN özeti olmadan gider; e-postalar yetkisiz görüntüleyene maskeli | `tests/test_server.py::test_bootstrap_login_and_sanitized_accounts`, `tests/test_server.py::test_staff_emails_masked_for_non_admins`, `tests/test_notify.py::test_email_field_validated_and_masked_in_audit` | — |
| G2-8 | I | Anonim emniyet bildiriminin sahibi ortaya çıkar | Anonim kayıtta `by` ve `station` yazılmaz; bildirim e-postası da anonim kalır | `tests/test_server.py::test_anonymous_safety_report`, `tests/test_server.py::test_anonymous_safety_notification_stays_anonymous`, `tests/test_sms.py::test_anonymous_report_has_no_identity` | Sunucu erişim günlüğü (Uvicorn) istek adresini tutar; günlüğe erişim sınırlı olmalı. Metnin içeriği kimliği ele verebilir |
| G2-9 | D | Giriş seliyle sunucu veya hesaplar yorulur | Hız sınırı; sayaç belleği sınırlı (50 000 anahtar) | `tests/test_server.py::test_failure_limiter_window_and_block` | Kimliği doğrulanmış istekler için genel istek sınırı yok; gerekirse önüne ters vekil sunucu |
| G2-10 | D | Çok büyük istek gövdesiyle bellek tüketilir | 2 MB sınırı; `Content-Length` yoksa (parçalı aktarım) gövde okunurken sayılır ve kesilir (5.3) | `tests/test_server.py::test_chunked_body_is_limited` | — |
| G2-11 | E | Rol yükseltme veya kritik değişiklik tek kişiyle yapılır | Dört göz ilkesi (rol, hesap silme, politika); son yönetici korunur | `tests/test_foureyes.py::test_role_change_needs_second_admin`, `tests/test_foureyes.py::test_delete_and_policy_change_need_cosign`, `tests/test_server.py::test_four_eyes_enforced_on_server`, `tests/test_cockpit_ai.py::test_last_admin_protected` | İlke varsayılan olarak kapalıdır; kurum açmalı |
| G2-12 | E | Eski veya değiştirilmiş istemciyle bilinen hata kullanılır | En düşük istemci sürümü (426); `enforce` kipinde onaysız özet reddedilir | `tests/test_client_guard.py::test_outdated_client_cannot_log_in`, `tests/test_client_guard.py::test_tampered_client_reported_then_enforced` | Bkz. G1-1 (özet bir işarettir) |
| G2-13 | S, R | Çevrimdışı kuyruk üzerinden başka personel adına kayıt | Kuyruktan gelen kayıt `offline` işaretlenir; oturum son 7 günde aynı istasyonda aynı personele ait değilse `by` yazılmaz, `unverified` eklenir; başka aktör adına yazım reddedilir | `tests/test_server.py::test_offline_spool_marks_records`, `tests/test_server.py::test_spool_cannot_claim_another_actor` | İstasyon anahtarını okuyabilen ve bir meslektaşın o istasyondaki oturum kimliğini bilen kişi, o meslektaş adına `offline` işaretli kayıt oluşturabilir. `offline` kayıtlar daha düşük güvenceyle değerlendirilmeli |

## G3 — Sunucu süreci ↔ işletim sistemi

| No | STRIDE | Tehdit | Karşı önlem | Doğrulama | Kalan risk |
|---|---|---|---|---|---|
| G3-1 | E | Sunucu süreci ele geçirilirse bilgisayarın tamamı ele geçer | Yetkisiz hizmet hesabı (Linux `gokvatan`, Windows LOCAL SERVICE, Docker uid 10001); sıkılaştırılmış systemd birimi; Docker'da salt okunur kök, `cap_drop: ALL`, `no-new-privileges` | CI: `linux-kurulum.sh` (`systemd-analyze security`, hizmet kullanıcısı), `docker-kurulum.sh` (uid, salt okunur kök), `windows-kurulum.ps1` (hizmet hesabı) | Windows'ta systemd düzeyinde sandbox yok; LOCAL SERVICE en düşük yerleşik hesaptır |
| G3-2 | I | Sunucu gizlileri (veritabanı parolası, TLS anahtarı) okunur | `sunucu.env` ve TLS anahtarı yalnızca yönetici ve hizmet hesabına okunur (Linux 640 root:gokvatan; Windows ACL) | CI: `windows-kurulum.ps1` (sunucu.env izinleri), `linux-kurulum.sh` | Bilgisayarın yöneticisi her zaman okuyabilir |
| G3-3 | T | Hizmet hesabıyla program dosyaları değiştirilir | Program dosyaları root / Administrators'a ait; hizmet hesabı yalnızca okur ve çalıştırır | CI: `windows-kurulum.ps1`, `linux-kurulum.sh` | — |
| G3-4 | D | Hizmet çöker veya durdurulamaz | systemd `Restart=on-failure`, NSSM yeniden başlatma; süreli durdurma, takılırsa süreç ağacı sonlandırılır | CI: `windows-kurulum.ps1` (durdurma), `linux-kurulum.sh` | — |

## G4 — Sunucu ↔ veritabanı

| No | STRIDE | Tehdit | Karşı önlem | Doğrulama | Kalan risk |
|---|---|---|---|---|---|
| G4-1 | T | Kayıt değiştirilir veya silinir | Hash zinciri ve zincir başı; doğrulama sunucu durumu ekranında ve `--status` ile; sondan silme zincir başıyla yakalanır | `tests/test_server.py::test_server_detects_tampering`, `tests/test_cockpit_ai.py::test_audit_chain_detects_deletion`, `tests/test_cockpit_ai.py::test_audit_chain_detects_tampering` | **Veritabanına yazma yetkisi olan biri zinciri baştan tutarlı biçimde yeniden hesaplayabilir** (zincir başı da veritabanındadır). Bunu yakalamak için dış çapa gerekir: yedeklerin `manifest.json` dosyası zincir başlarını içerir; yedekler başka bir bilgisayarda değiştirilemez biçimde saklanmalı ve zincir başları düzenli karşılaştırılmalı |
| G4-2 | I | Veritabanı veya yedek sızar | İstasyon anahtarları ve jetonlar yalnızca özetle; PIN'ler PBKDF2 | `tests/test_server.py::test_bootstrap_login_and_sanitized_accounts` | Kayıt içerikleri (görüşme, emniyet bildirimi) açık metindir: disk / veritabanı şifreleme ve yedek şifreleme rehberi `docs/SUNUCU_KURULUM.md` |
| G4-3 | T | Kurcalanmış yedek geri yüklenir | Manifestteki dosya özetleri ve zincirler doğrulanır; yalnızca boş veritabanına geri yükleme; bozuk zincir yedeğe alınmaz | `tests/test_backup.py::test_tampered_backup_is_rejected`, `tests/test_backup.py::test_broken_chain_is_not_backed_up`, `tests/test_backup.py::test_backup_and_restore_roundtrip` | Manifest de değiştirilip tüm özetler yeniden hesaplanırsa yakalanmaz; yedeğin kendisi korunmalı (G4-1) |

## G5 — Sunucu ↔ SMTP

| No | STRIDE | Tehdit | Karşı önlem | Doğrulama | Kalan risk |
|---|---|---|---|---|---|
| G5-1 | I | SMTP parolası sızar | Parola yalnızca sunucuda; istemciye hiç gönderilmez (`password_set` bilgisi döner) | `tests/test_notify.py::test_smtp_password_kept_and_auth_error` | Şifresiz kip (yalnızca iç ağ testi) seçilebilir |
| G5-2 | S | Sahte uyarı e-postası | — | — | Kurumun e-posta altyapısının sorumluluğu (SPF, DKIM, DMARC); kapsam dışı |
| G5-3 | D | E-posta gönderilemez | Gönderim sonucu kayda yazılır; onaylanmayan bildirim üst kademeye iletilir; uygulama içi bildirim kutusu e-postadan bağımsızdır | `tests/test_notify.py::test_send_failure_is_recorded`, `tests/test_notify.py::test_escalation_after_timeout` | — |

## G6 — İstasyon ↔ dış veri

| No | STRIDE | Tehdit | Karşı önlem | Doğrulama | Kalan risk |
|---|---|---|---|---|---|
| G6-1 | T | METAR / rüzgar verisi yanlış veya sahte | HTTPS ile bilinen kaynaklar; çözümleme hataya dayanıklı; yalnızca karar desteği, elle giriş mümkün | `tests/test_avionics.py::test_parse_metar_full`, `tests/test_avionics.py::test_parse_metar_us_units` | Veri imzalı değildir; operasyonel karar onaylı kaynaklardan verilir (README notu) |
| G6-2 | D | Dış servis erişilemez | Program bu veriler olmadan çalışır; zaman aşımı kısa, istek iş parçacığında | — (arayüz ekran testlerinde dış servis kapalıyken çalışma görüldü) | — |

## G7 — Köprü (127.0.0.1) ↔ yerel araçlar

| No | STRIDE | Tehdit | Karşı önlem | Doğrulama | Kalan risk |
|---|---|---|---|---|---|
| G7-1 | S | Yerel bir süreç köprüyü yetkisiz kullanır | Yalnızca 127.0.0.1; `X-Bridge-Token` sabit zamanlı karşılaştırma; IP izin listesi, istek sınırı, acil kilit; anahtar yenilenebilir | `tests/test_cockpit_ai.py::test_bridge_health_and_auth`, `tests/test_security.py::test_firewall_rules`, `tests/test_security.py::test_bridge_token_rotation_and_lockdown` | Aynı işletim sistemi kullanıcısıyla çalışan her süreç anahtar dosyasını okuyabilir; köprü aynı kullanıcının süreçlerine güvenir |
| G7-2 | D | Büyük veya bozuk istekle köprü yorulur | 64 KB gövde sınırı (413), bozuk JSON / eksik alan reddi (400), istek sınırı | `tests/test_cockpit_ai.py::test_bridge_rejects_bad_input`, `tests/test_security.py::test_firewall_rules` | — |

## G8 — İstasyon ↔ ADS-B alıcısı

ADS-B ve Mod-S yayınları şifresiz ve kimlik doğrulamasızdır: konum, kimlik ve acil durum kodu hava aracının kendi
bildirimidir. Ucuz bir verici ile sahte iz üretilebilir. Bu sınırda program yalnızca alıcıdan **okur**.

| No | STRIDE | Tehdit | Karşı önlem | Doğrulama | Kalan risk |
|---|---|---|---|---|---|
| G8-1 | S | Sahte hava aracı veya sahte konum yayını (spoofing) | Alan ve aralık denetimi; fiziksel olarak imkânsız konum sıçraması reddedilir; ekranda ve belgelerde verinin kimlik doğrulamasız olduğu belirtilir; yalnızca karar desteği | `tests/test_adsb.py::test_tracker_rejects_impossible_position_jump`, `tests/test_adsb.py::test_parse_sbs_discards_out_of_range_values` | Kendi içinde tutarlı uydurulmuş bir iz ayırt edilemez. Çok kaynaklı doğrulama (MLAT, birincil radar, kurumun onaylı gözetim sistemi) bu programda yoktur |
| G8-2 | T | Bozuk veya kötü niyetli girdiyle ayrıştırıcının çökertilmesi | Satır 512 bayt, TCP tamponu 64 KB, aircraft.json yanıtı 8 MB ile sınırlı; ICAO adresi ve alanlar düzenli ifadeyle doğrulanır; hatalı satır atlanır, okuma sürer | `tests/test_adsb.py::test_parse_sbs_rejects_malformed_lines`, `tests/test_adsb.py::test_json_source_polls_http_and_limits_size`, `tests/test_adsb.py::test_read_records_accepts_own_format_and_plain_sbs` | — |
| G8-3 | D | Çok sayıda sahte izle istasyonun yorulması | İz sayısı 3.000 ile sınırlı (aşan iz alınmaz, sayılır); 600 izde değerlendirme adımı yaklaşık 50 ms | `tests/test_adsb.py::test_tracker_derives_velocity_prunes_and_limits` | Sınıra ulaşıldığında gerçek yeni izler de alınmaz (sayaç doğrulama raporunda görünür) |
| G8-4 | D | Alıcı veya ağ kesintisi; ekranda eski trafiğin güncel sanılması | 10 sn veri gelmezse en üst öncelikli **GÖZETİM VERİSİ YOK** uyarısı ve kırmızı durum çubuğu; 12 sn güncellenmeyen iz son konum olarak gösterilir, taramadan çıkar; bağlantı kendiliğinden yeniden kurulur | `tests/test_adsb.py::test_sbs_source_reads_tcp_feed_records_it_and_reports_loss`, `tests/test_adsb.py::test_ops_engine_live_correlation_conflict_emergency_and_feed_loss` | — |
| G8-5 | T, E | Yetkisiz kişinin kaynağı değiştirmesi (ör. kayıttan oynatmayı canlı veri gibi göstermesi) | Kaynak penceresi yalnızca `admin.users` / `security.manage`; değişiklik denetim kaydına ve bildirime gider; bilgisayar geneli ayar varsa uygulamadan değiştirilemez; kayıttan oynatmada durum çubuğunda "Kayıttan oynatma" ve kayıt saati sürekli görünür | `tests/test_adsb.py::test_traffic_config_roundtrip_validation_and_machine_lock`, `tests/test_gui.py::test_live_traffic_from_recording` | Kullanıcı ayar dosyasına işletim sisteminde yazabilen kişi kaynağı değiştirebilir; kurumda bilgisayar geneli ayar kullanılmalıdır (MIMARI bölüm 6) |
| G8-6 | I | Kayıt dosyalarının dışarı çıkması | ADS-B yayını kamuya açıktır; kayıtlar kullanıcı veri klasöründedir, kayıt varsayılan olarak kapalıdır | — | Kurumun veri saklama politikasına göre kayıt klasörü düzenli temizlenmelidir |

## G9 — Güncelleme kanalı (kurulum kaynağı / merkezi sunucu → istasyon programı)

Program dosyaları ya kurulum klasöründen (sihirbaz, betik) ya da merkezi sunucudan (otomatik güncelleme) gelir.
Güncellemeyi yönetici (Windows'ta SYSTEM görevi, Linux'ta root zamanlayıcısı) çalıştırır; personel kurulum
klasörüne yazamaz. Güven çapası merkezi sunucudur: sunucunun kendi program özeti onaylıdır ve istasyon yalnızca
sunucunun sürümünü alır.

| No | STRIDE | Tehdit | Karşı önlem | Doğrulama | Kalan risk |
|---|---|---|---|---|---|
| G9-1 | S, T | Sahte sunucu veya ağda araya girme ile değiştirilmiş program dağıtılması | TLS ve kurum kök sertifikası (istasyon ayarındaki `ca`); istasyon anahtarı; her dosya indirildikten sonra dosya listesindeki SHA-256 özetle ve boyutla karşılaştırılır, hazırlanan sürümün tamamı listeye karşı doğrulanır; listenin program özeti yeniden hesaplanıp beyan edilenle karşılaştırılır | `tests/test_kurulum.py::test_station_updates_from_server_downloading_only_changed_files`, `tests/test_kurulum.py::test_failed_update_leaves_active_version_untouched`, `tests/test_kurulum.py::test_manifest_rejects_bad_version_digest_and_missing_entry` | Dosya listesi ayrıca imzalanmaz: ele geçirilmiş merkezi sunucu veya `http://` ile kurulmuş istasyon değiştirilmiş program alabilir. Üretimde yalnızca `https://`; ileride listenin çevrimdışı anahtarla imzalanması (YOL_HARITASI) |
| G9-2 | T, E | Dosya listesiyle kurulum klasörü dışına yazma (`../`, mutlak yol, sürücü harfi) veya izin verilmeyen dosya (sunucu kodu, derlenmiş dosya) | Yol ve ad denetimi: yalnızca bilinen giriş dosyaları ve `gokvatan/`, `cockpit_ai/`, `avionics/` altı; `..`, ters bölü, `:`, gizli ad, `__pycache__`, `.pyc`, `cockpit_ai/server/` reddedilir; dosya sayısı ve boyutu sınırlı | `tests/test_kurulum.py::test_manifest_rejects_unsafe_entries`, `tests/test_kurulum.py::test_manifest_matches_client_digest_and_excludes_server_code` | — |
| G9-3 | T | Kurulumdaki kurcalanmış bir dosyanın güncellemeyle yeni sürüme taşınması | Yeniden kullanılacak her yerel dosyanın özeti yeniden hesaplanır; uyuşmayan dosya kullanılmaz, kaynaktan temizi alınır ("onarıldı"); güncel görünen kurulumda da tüm içerik doğrulanır, fazladan dosya uyuşmazlıktır | `tests/test_kurulum.py::test_current_older_and_repair` | Güncelleme yapılmayan süre içinde kurcalama, istemci bütünlük denetimi ve program özetiyle (G1) yakalanır |
| G9-4 | T | Eski, açığı bilinen sürüme düşürme (downgrade) | Kaynaktaki sürüm etkin sürümden eskiyse güncelleme yapılmaz ve günlüğe yazılır; eski sürüme yalnızca yerel `geri-al` ya da açık izinle dönülür | `tests/test_kurulum.py::test_current_older_and_repair` | Sunucuda `GOKVATAN_MIN_CLIENT` ile eski istemcilerin oturumu da engellenmelidir |
| G9-5 | D | Yarıda kalan güncellemeyle programın açılmaz hale gelmesi; disk dolması | Yeni sürüm ayrı klasöre hazırlanır, tümüyle doğrulanmadan etkinleşmez; hata olursa yarım klasör silinir; etkin sürüm tek atomik yazmayla değişir; önceden boş alan denetimi; yalnızca iki sürüm saklanır; değişmeyen dosyalar sabit bağlantıyla paylaşılır; günlük 256 KB'ta kısaltılır; sıkıştırılmış veri boyut sınırıyla açılır (sıkıştırma bombası) | `tests/test_kurulum.py::test_failed_update_leaves_active_version_untouched`, `tests/test_kurulum.py::test_lock_and_disk_space`, `tests/test_kurulum.py::test_install_update_reuses_unchanged_files_rollback_and_prune` | — |
| G9-6 | E | Personelin etkin sürüm kaydını veya başlatıcıyı değiştirip kendi kodunu çalıştırması | Kurulum kökü, `guncel.json`, `baslat.pyw` ve sürüm klasörleri yalnızca yönetici / SYSTEM / root'a yazılabilir; başlatıcı yalnızca `surumler/` altındaki ve `main.py` içeren klasörü çalıştırır | CI: `windows-kurulum.ps1`, `linux-kurulum.sh` | Yönetici hesabı ele geçirilirse koruma yoktur (G1, `docs/ISTEMCI_KORUMASI.md`) |
| G9-7 | I | Güncelleme ucundan sunucu kodunun veya başka dosyaların okunması | Uç istasyon anahtarı ister; dosya yol ile değil yalnızca listedeki özetle istenir; liste sunucu kodunu ve izin verilmeyen dosyaları içermez; sunucuda değişen dosya için eski özet artık sunulmaz | `tests/test_kurulum.py::test_station_updates_from_server_downloading_only_changed_files`, `tests/test_kurulum.py::test_server_feed_follows_changed_files_and_station_file_errors` | İstasyon programı gizli değildir (her istasyonda zaten vardır) |
| G9-8 | E | Yükseltilmiş haklarla çalışan güncelleme görevinin kötüye kullanılması | Görev, yalnızca yöneticinin yazabildiği klasördeki etkin sürümün kodunu ve bilgisayar geneli istasyon ayarını kullanır; kullanıcı ortam değişkenleri `-E -s` ile yok sayılır; Linux'ta `NoNewPrivileges`, `ProtectSystem=full`, `ProtectHome`, yalnızca kurulum klasörüne yazma | CI: `linux-kurulum.sh`, `windows-kurulum.ps1` | Ele geçirilmiş merkezi sunucunun dağıttığı kod bir sonraki güncellemede yükseltilmiş haklarla çalışır (G9-1 ile aynı güven çapası) |
| G9-9 | R | Hangi istasyonun ne zaman hangi sürüme geçtiğinin bilinmemesi | Her kurulum, güncelleme, denetim, geri alma ve hata `guncelleme.jsonl`'a yazılır; açık programda yeni sürüm operasyon kaydına işlenir; Windows'ta Uygulamalar listesinde sürüm görünür | `tests/test_kurulum.py::test_install_update_reuses_unchanged_files_rollback_and_prune`, `tests/test_kurulum.py::test_launcher_runs_active_version_and_staged_notice` | Günlük istasyondadır; merkezi toplama (SIEM) kurumun işidir |
| G9-10 | S, T | Değiştirilmiş kurulum programının (exe) veya içindeki Python / paketlerin dağıtılması; kurulum sırasında paket deposundan başka paket çekilmesi | Exe her gönderimde otomatik testte temiz makinede üretilir; derleyici sabit sürümle ve SHA-256 denetimiyle indirilir; exe'nin SHA-256 özeti yanında yayımlanır; paketler yalnızca exe'nin içinden kurulur (`PIP_NO_INDEX`), paket deposuna bağlanılmaz; anahtar komut satırında değil dosyada verilir ve günlüklere yazılmaz | `tests/test_exe.py::test_inno_script_matches_payload_and_install_script`, CI: `windows-exe.ps1` | Exe kod imzalama sertifikasıyla imzalanmamıştır: indiren kişi özeti elle karşılaştırmalıdır; kurumsal dağıtımda kurumun imzası gerekir. Paketlerin özetleri sabitlenmemiştir (`--require-hashes` yok), üretim anında PyPI'dan alınır |

## G10 — İstasyon ↔ uçuş tarifesi kaynağı (dosya / servis)

| No | STRIDE | Tehdit | Karşı önlem | Doğrulama | Kalan risk |
|---|---|---|---|---|---|
| G10-1 | T | Bozuk, boş veya kötü niyetli tarife verisi | 16 MB ve 20.000 satır sınırı, alan doğrulama; çoğu bozuk ya da boş veri eldeki tarifeyi silmez | `tests/test_schedule.py::test_unusable_sources_are_rejected` | İçeriği doğru görünen yanlış tarife ayırt edilemez; kaynak dosyanın yazma izni kurumca sınırlanmalıdır |
| G10-2 | D | Kaynak kesilince eski tarifenin güncel sanılması | "TARİFE GÜNCEL DEĞİL" uyarısı, son okuma zamanı | `tests/test_schedule.py::test_feed_keeps_last_good_schedule`, `tests/test_schedule.py::test_stale_schedule_raises_alert` | — |
| G10-3 | I | Servis anahtarının sızması | Yalnızca https; başka sunucuya yönlendirme izlenmez; kayda, önbelleğe ve hata metnine yazılmaz | `tests/test_schedule.py::test_http_source_and_key`, `tests/test_schedule.py::test_validation` | Anahtar istasyondaki ayar dosyasında açık durur: yalnızca okuma yetkili anahtar kullanılmalıdır |
| G10-4 | S | Tarifeden hesaplanan konumun gerçek konum sanılması | Haritada sürekli uyarı yazısı, kesikli sembol; çatışma, yakıt ve saha taramasına girmez | `tests/test_schedule.py::test_schedule_replaces_sample_flights` | — |

## Genel: tedarik zinciri ve işletme

| No | Tehdit | Durum | Öneri |
|---|---|---|---|
| X-1 | Bağımlılık paketlerinden kötü amaçlı kod | Paketler PyPI'dan sürüm alt sınırıyla kurulur; özet sabitlemesi yok | Üretimde kurum içi paket aynası ve `pip install --require-hashes` |
| X-2 | Docker taban imajı değişir | `python:3.12-slim`, `postgres:16-alpine` etiketle | Üretimde özet (digest) ile sabitleme, imaj taraması |
| X-3 | GitHub Actions eylemleri değişir | Eylemler ana sürüm etiketiyle (`@v4`, `@v5`) | Commit özetiyle sabitleme |
| X-4 | Saat kayması (oturum süreleri, kayıt zamanları) | Sunucu kendi saatini kullanır | Sunucu ve istasyonlarda NTP |
| X-5 | Günlüklerde gizli bilgi | Uvicorn erişim günlüğü yol ve adres tutar; PIN ve jeton başlıkta / gövdede, günlüğe yazılmaz | Günlük klasörüne erişim yalnızca yönetici |

## Bu çalışmada bulunan ve giderilen hatalar (5.3)

1. **Oturuma bağlanmamış jetonun süresi dolmuyordu** (G2-3). Düzeltme: jetonun kendi azami ömrü.
2. **Parçalı aktarımda gövde sınırı atlanıyordu** (G2-10): kimliği doğrulanmamış bellek tüketme. Düzeltme:
   gövde okunurken sayılır.
3. **Belge sürüm çakışması test edilmiyordu** (G2-5). Test eklendi; davranış doğruydu.

İlk ikisi için önce hatanın var olduğunu gösteren test yazıldı, düzeltmeden sonra geçtiği görüldü.

## Gözden geçirme

Bu belge her sürümde, yeni bir uç, yeni bir kayıt türü veya yeni bir kurulum biçimi eklendiğinde güncellenir.
Kalan riskler kurumun bilgi güvenliği birimince kabul edilmeli veya ek önlemle kapatılmalıdır.
