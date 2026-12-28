# GÖKVATAN — Gereksinim izlenebilirlik tablosu

Sürüm 5.4.0 itibarıyla geçerlidir. Her gereksinim, onu karşılayan koda ve doğrulayan teste
bağlanmıştır. Tehditler ve karşı önlemler `docs/TEHDIT_MODELI.md`, mimari `docs/MIMARI.md` dosyasındadır.

**Otomatik denetim** (`tests/test_traceability.py`, her gönderimde GitHub Actions'ta çalışır):
- bu belgede ve tehdit modelinde geçen her `tests/...::test_...` başvurusu gerçek bir test fonksiyonudur;
- geçen her dosya ve kurulum betiği vardır;
- `tests/` altındaki **her test en az bir gereksinime bağlıdır** (bağlanmamış test kalırsa otomatik test başarısız olur);
- gereksinim numaraları tekildir ve her gereksinimin en az bir doğrulaması (test veya `CI:` kurulum denetimi) vardır.

Yeni bir test veya gereksinim eklendiğinde bu tablo aynı değişiklikte güncellenir.

Kaynak sütunu gereksinimin dayandığı düzenlemeyi gösterir. Sistem bir karar destek aracıdır; düzenlemeye
uygunluk beyanı değildir. *İç gereksinim*: kurumun / projenin kendi gereksinimi.

Özet: 85 gereksinim, 220 doğrulama başvurusu.

---

## Havacılık hesapları

Karar desteği olarak sunulan hesaplar. Sonuçlar personelin değerlendirmesine sunulur.

| No | Gereksinim | Kaynak | Kod | Doğrulama |
|---|---|---|---|---|
| AV-01 | Büyük daire mesafesi, varış noktası, segmentin sahayı kesmesi ve rüzgar üçgeni doğru hesaplanır | Seyrüsefer temel bağıntıları | `avionics/geo.py` | `tests/test_avionics.py::test_haversine_ist_esb`, `tests/test_avionics.py::test_destination_roundtrip`, `tests/test_avionics.py::test_segment_distance_catches_mid_leg_crossing`, `tests/test_avionics.py::test_wind_triangle_headwind` |
| AV-02 | Trafik çakışması STCA ve TCAS-II mantığıyla değerlendirilir (CPA, tau, TA / RA, koordineli manevra); dikey ayrımı yeterli ve ayrılan trafik uyarı üretmez; operasyon motoru eğitim çiftinde uyarı verir | ICAO Annex 10 Cilt IV (ACAS II) | `avionics/conflict.py`, `gokvatan/ops.py` | `tests/test_avionics.py::test_head_on_conflict_gives_ra_and_coordinated_maneuver`, `tests/test_avionics.py::test_vertical_separation_clears`, `tests/test_avionics.py::test_diverging_traffic_clear`, `tests/test_avionics.py::test_tcas_ra_response_resolves_head_on_conflict`, `tests/test_gokvatan.py::test_ops_engine_raises_tcas_alert_for_training_pair` |
| AV-03 | Yakıt planı taksi, seyir, beklenmeyen durum, alternatif ve son yedek bileşenleriyle hesaplanır (pistonlu uçakta 45 dk); karşı rüzgar seyir yakıtını artırır; MINIMUM / MAYDAY FUEL seviyeleri izlenir | ICAO Annex 6 Kısım I | `avionics/fuel.py`, `cockpit_ai/engine.py` | `tests/test_avionics.py::test_fuel_plan_components`, `tests/test_avionics.py::test_headwind_increases_trip_fuel`, `tests/test_avionics.py::test_fuel_monitor_levels`, `tests/test_avionics.py::test_piston_reserve_45_min`, `tests/test_cockpit_ai.py::test_engine_fuel_plan` |
| AV-04 | Kısıtlı sahada dikey limitler, aktiflik ve segment ihlali denetlenir; ihlale kalan süre hesaplanır; NOTAM sahasındaki uçuş için uyarı üretilir | ICAO Annex 11, AIP ENR 5 | `avionics/airspace.py`, `gokvatan/ops.py` | `tests/test_avionics.py::test_zone_vertical_limits`, `tests/test_avionics.py::test_time_to_infringement`, `tests/test_gokvatan.py::test_airspace_alert_for_flight_inside_notam` |
| AV-05 | Rota kısıtlı sahalardan kaçınır ve doğrudan rotaya yakın kalır; engel yoksa doğrudan rota önerilir | İç gereksinim | `avionics/routing.py` | `tests/test_avionics.py::test_route_vertex_only_bug_fixed`, `tests/test_avionics.py::test_router_avoids_zone_and_stays_close_to_direct`, `tests/test_avionics.py::test_router_direct_when_clear`, `tests/test_avionics.py::test_suggest_returns_legacy_dicts` |
| AV-06 | METAR çözümlenir (rüzgar, görüş, bulut, ABD birimleri); pist rüzgar bileşeni ve yoğunluk irtifası hesaplanır | ICAO Annex 3, WMO FM 15 | `avionics/weather.py`, `cockpit_ai/engine.py` | `tests/test_avionics.py::test_parse_metar_full`, `tests/test_avionics.py::test_parse_metar_lifr_fog`, `tests/test_avionics.py::test_parse_metar_us_units`, `tests/test_avionics.py::test_runway_wind_picks_into_wind_runway`, `tests/test_avionics.py::test_density_altitude_hot_high`, `tests/test_cockpit_ai.py::test_engine_metar_decoding` |
| AV-07 | Divert meydanları erişilebilirlik, pist uzunluğu, yakıt ve meydan havasına (kategori, yan rüzgar limiti, tehlikeli hava) göre sıralanır | ICAO Annex 6 Kısım I | `avionics/diversion.py`, `avionics/airports.py`, `cockpit_ai/engine.py` | `tests/test_avionics.py::test_diversion_prefers_reachable_long_runway`, `tests/test_avionics.py::test_diversion_fuel_limits`, `tests/test_cockpit_ai.py::test_engine_divert`, `tests/test_avionics.py::test_diversion_weather_and_crosswind_lower_the_score`, `tests/test_avionics.py::test_nearest_airports_filters` |
| AV-08 | Uçuş görev süresi tablosu, dinlenme ihlali ve WOCL denetlenir; MEL sorgusu | EASA ORO.FTL | `avionics/fatigue.py`, `cockpit_ai/engine.py` | `tests/test_avionics.py::test_fdp_table`, `tests/test_avionics.py::test_fatigue_rest_violation`, `tests/test_avionics.py::test_fatigue_wocl`, `tests/test_cockpit_ai.py::test_engine_ftl_and_mel` |
| AV-09 | Motor trend izlemesi bozulmayı ve olayı tespit eder, normal motorda uyarı vermez | İç gereksinim | `avionics/health.py` | `tests/test_avionics.py::test_health_detects_degradation_and_event`, `tests/test_avionics.py::test_health_normal_engine` |
| AV-10 | Kuş çarpması riski irtifa ve göç dönemine göre değerlendirilir | ICAO Doc 9137 Kısım 3 | `avionics/birdstrike.py` | `tests/test_avionics.py::test_bird_risk_low_altitude_migration_season` |
| AV-11 | Kinematik simülasyon uçuşu ilerletir ve indirir | İç gereksinim | `avionics/sim.py` | `tests/test_avionics.py::test_simulator_progresses_and_lands` |

## Operasyon

| No | Gereksinim | Kaynak | Kod | Doğrulama |
|---|---|---|---|---|
| OP-01 | Uçuş verisi yerleşik uçuşlarla başlar; meydan ve uçak tip kodları doğrulanır | İç gereksinim | `gokvatan/models.py`, `gokvatan/config.py`, `avionics/airports.py` | `tests/test_gokvatan.py::test_datamgr_seeds_builtin_flights`, `tests/test_gokvatan.py::test_airport_validation`, `tests/test_gokvatan.py::test_type_codes` |
| OP-02 | Operasyon kaydı insanın okuyabileceği metinle gösterilir | İç gereksinim | `gokvatan/models.py` | `tests/test_gokvatan.py::test_describe_record_is_human_readable` |
| OP-03 | Çevrimdışı harita Türkiye'yi kapsar | İç gereksinim | `gokvatan/mapdata.py` | `tests/test_gokvatan.py::test_basemap_contains_turkey` |
| OP-04 | Yolcu hakları: tazminat, ikram ve iade eşikleri | SHGM SHY-YOLCU | `gokvatan/passenger.py` | `tests/test_gokvatan.py::test_passenger_compensation`, `tests/test_gokvatan.py::test_passenger_care_and_refund_thresholds` |
| OP-05 | Uçuş operasyon raporu PDF olarak üretilir | İç gereksinim | `gokvatan/reporting.py` | `tests/test_gokvatan.py::test_pdf_report` |
| OP-06 | Vardiya devrinde özet role göre hazırlanır; devralan aynı rolde olmalı ve kendi PIN'iyle onaylar; geçmiş yetkiye göre görünür | İç gereksinim (devir teslim prosedürü) | `gokvatan/handover.py` | `tests/test_handover.py::test_snapshot_respects_role`, `tests/test_handover.py::test_sign_requires_same_role_and_pin`, `tests/test_handover.py::test_history_visibility_and_period`, `tests/test_server.py::test_verify_purposes` |
| OP-07 | NOTAM çözümlenir, hatalar okunur biçimde bildirilir; içe aktarmada değiştirme, iptal ve yineleme işlenir; elle iptal gerekçe ister; gelen klasörü otomatik içe aktarılır | ICAO Annex 15, PANS-AIM (Doc 10066) | `gokvatan/notam.py` | `tests/test_notam.py::test_parse_area_notam`, `tests/test_notam.py::test_parse_errors_are_readable`, `tests/test_notam.py::test_import_replace_cancel_and_duplicates`, `tests/test_notam.py::test_manual_cancel_requires_reason`, `tests/test_notam.py::test_inbox_folder_is_imported_and_moved` |
| OP-08 | NOTAM geçerlilik ve UTC takvimi uygulanır; sahalar haritaya, pist kapanışları divert hesabına yansır (yalnızca ilgili pist); uçuş brifingi ve PDF; vardiya devrinde yeni ve sona eren NOTAM'lar | ICAO Annex 15 | `gokvatan/notam.py` | `tests/test_notam.py::test_zone_validity_and_schedule_utc`, `tests/test_notam.py::test_apply_puts_zones_on_map_and_closures_into_divert`, `tests/test_notam.py::test_runway_closure_removes_only_that_runway`, `tests/test_notam.py::test_flight_briefing_and_pdf`, `tests/test_notam.py::test_handover_lists_new_and_expiring` |
| OP-09 | Belgeler otomatik yazdırılır: önce ağ yazıcısı, olmazsa USB yazıcı, hiçbiri yoksa dosyaya kaydedilir ve uygulama içinde bildirilir; yazıcılar Windows ve CUPS'ta (CUPS yoksa da) bulunur | İç gereksinim | `gokvatan/printing.py` | `tests/test_printing.py::test_classify_ports`, `tests/test_printing.py::test_parse_lpstat_and_order_network_first`, `tests/test_printing.py::test_parse_windows_printers`, `tests/test_printing.py::test_network_printer_used_first`, `tests/test_printing.py::test_falls_back_to_usb_when_network_fails`, `tests/test_printing.py::test_no_printer_saves_and_reports`, `tests/test_printing.py::test_auto_print_setting`, `tests/test_printing.py::test_discover_without_cups` |
| OP-10 | Açılış animasyonu: varlıklar programın içinde, kareler süreleriyle çözülür, en-boy oranı korunur, kapatılabilir | İç gereksinim | `gokvatan/intro.py` | `tests/test_intro.py::test_assets_present`, `tests/test_intro.py::test_frames_decode_with_durations`, `tests/test_intro.py::test_fit_keeps_aspect`, `tests/test_intro.py::test_settings_and_switches` |
| OP-11 | Operasyon asistanı rol kapsamında yanıt verir, yetkisiz istekleri reddeder; siber güvenlik rolüne denetim özeti verir | İç gereksinim | `cockpit_ai/engine.py` | `tests/test_cockpit_ai.py::test_engine_role_enforcement`, `tests/test_cockpit_ai.py::test_engine_audit_summary_for_cyber` |
| OP-12 | Localhost köprüsü EFB / tablet için canlı durum ve hesap araçlarını sunar | İç gereksinim | `cockpit_ai/bridge.py` | `tests/test_cockpit_ai.py::test_bridge_live_state_and_tools` |

## Gözetim verisi (ADS-B)

Gerçek alıcıdan gelen veri burada otomatik testte yerel TCP / HTTP sunucusuyla ve kayıtlarla sınanır; gerçek antenle
doğrulama QC koşulu K-1'dir (bkz. `gokvatan/surveillance_check.py`).

| No | Gereksinim | Kaynak | Kod | Doğrulama |
|---|---|---|---|---|
| GZT-01 | SBS-1 mesajları ayrıştırılır (tür 1–8, yer ve acil durum bayrakları, satırın kendi zamanı); bozuk, aşırı uzun ve tanımsız satırlar reddedilir; aralık dışı değerler (enlem / boylam, irtifa, 0,0 konumu, sekizlik olmayan SSR kodu) atılır | SBS-1 (BaseStation) çıkış biçimi | `avionics/adsb.py` | `tests/test_adsb.py::test_parse_sbs_message_types_and_flags`, `tests/test_adsb.py::test_parse_sbs_rejects_malformed_lines`, `tests/test_adsb.py::test_parse_sbs_discards_out_of_range_values` |
| GZT-02 | aircraft.json ayrıştırılır; alıcının artık duymadığı hava aracı ve eskimiş konum alınmaz; eski alan adları da okunur | aircraft.json çıkış biçimi | `avionics/adsb.py` | `tests/test_adsb.py::test_parse_json_readsb_and_legacy_fields` |
| GZT-03 | Mesajlar hava aracı başına tek ize birleşir; fiziksel olarak imkânsız konum sıçraması reddedilir (art arda tutarlıysa kabul edilir); hız konumdan türetilir; güncellenmeyen iz önce son konum olarak gösterilir, sonra düşer; iz sayısı sınırlıdır; çağrı işareti plan yazımıyla eşleşecek biçimde normalleştirilir | İç gereksinim (gözetim verisi bütünlüğü) | `avionics/adsb.py` | `tests/test_adsb.py::test_tracker_merges_messages_into_one_track`, `tests/test_adsb.py::test_tracker_rejects_impossible_position_jump`, `tests/test_adsb.py::test_tracker_derives_velocity_prunes_and_limits`, `tests/test_adsb.py::test_callsign_key_matches_plan_spelling` |
| GZT-04 | Alıcıya TCP (SBS) ve HTTP (aircraft.json) üzerinden salt okunur bağlanılır; yanıt boyutu sınırlıdır; veri kesilince durum "VERİ YOK" olur; gelen ham veri zaman damgasıyla kaydedilir | İç güvenlik gereksinimi | `gokvatan/traffic.py` | `tests/test_adsb.py::test_sbs_source_reads_tcp_feed_records_it_and_reports_loss`, `tests/test_adsb.py::test_json_source_polls_http_and_limits_size` |
| GZT-05 | Kayıt kendi zamanlamasıyla (× hız) oynatılır; GÖKVATAN kayıt biçimi ve düz SBS satırları okunur; alıcısız denemek için sentetik örnek kayıt üretilir | İç gereksinim | `gokvatan/traffic.py`, `avionics/adsb.py` | `tests/test_adsb.py::test_replay_source_plays_recording_on_its_own_clock`, `tests/test_adsb.py::test_read_records_accepts_own_format_and_plain_sbs`, `tests/test_adsb.py::test_sample_recording_command` |
| GZT-06 | Trafik kaynağı ayarı doğrulanır; bilgisayar geneli ayar kullanıcı ayarına üstün gelir ve uygulamadan değiştirilemez | İç güvenlik gereksinimi | `gokvatan/traffic.py`, `cockpit_ai/paths.py` | `tests/test_adsb.py::test_traffic_config_roundtrip_validation_and_machine_lock` |
| GZT-07 | Canlı izler çağrı işaretiyle uçuş planına bağlanır (plan kaydı değişmez); STCA çatışma uyarısı (meydan çevresinde alçak irtifada bastırılır), saha ihlali, acil durum kodu (7500 / 7600 / 7700) ve gözetim verisi kesintisi uyarıları üretilir; son konumdaki iz çatışma taramasına girmez | ICAO Doc 4444 (SSR acil durum kodları), STCA ilkeleri | `gokvatan/ops.py` | `tests/test_adsb.py::test_ops_engine_live_correlation_conflict_emergency_and_feed_loss`, `tests/test_adsb.py::test_ops_engine_replays_synthetic_recording_with_plan_correlation` |
| GZT-08 | Kayıt doğrulama aracı veri niteliğini, kesintileri, acil durum kodlarını ve verilen tüm uyarıları raporlar (Markdown, CSV); sentetik kayıt ayrıca işaretlenir | QC K-1 | `gokvatan/surveillance_check.py` | `tests/test_adsb.py::test_surveillance_check_reports_gaps_alerts_and_emergencies`, `tests/test_adsb.py::test_surveillance_check_marks_synthetic_recording` |

## Emniyet Yönetim Sistemi

| No | Gereksinim | Kaynak | Kod | Doğrulama |
|---|---|---|---|---|
| EYS-01 | Risk 5x5 olasılık / şiddet matrisiyle değerlendirilir | ICAO Doc 9859 | `gokvatan/sms.py` | `tests/test_sms.py::test_risk_matrix_matches_icao`, `tests/test_sms.py::test_parse_helpers` |
| EYS-02 | Olay bildirimi doğrulanır; görünürlük yetkiye bağlıdır; anonim bildirimde kimlik ve istasyon tutulmaz | ICAO Annex 19, Doc 9859 (adil kültür) | `gokvatan/sms.py`, `cockpit_ai/server/rules.py` | `tests/test_sms.py::test_submit_validation_and_visibility`, `tests/test_sms.py::test_anonymous_report_has_no_identity`, `tests/test_server.py::test_anonymous_safety_report` |
| EYS-03 | Değerlendirmeyi yalnızca Emniyet Yöneticisi yapar; tolere edilemez risk bildirim üretir | ICAO Doc 9859 | `gokvatan/sms.py` | `tests/test_sms.py::test_only_manager_assesses_and_intolerable_notifies` |
| EYS-04 | Düzeltici faaliyet ve kapanış kuralları; kabul edilebilir risk faaliyetsiz kapanır; bildirim reddedilebilir | ICAO Doc 9859 | `gokvatan/sms.py` | `tests/test_sms.py::test_actions_and_close_rules`, `tests/test_sms.py::test_acceptable_risk_closes_without_actions_and_reject` |
| EYS-05 | Geciken faaliyet günde bir kez bildirilir | İç gereksinim | `gokvatan/sms.py` | `tests/test_sms.py::test_overdue_notified_once_per_day` |
| EYS-06 | Emniyet performans göstergeleri hesaplanır; raporlar PDF olarak üretilir | ICAO Annex 19 (SPI) | `gokvatan/sms.py` | `tests/test_sms.py::test_indicators_and_pdfs` |

## Bildirim

| No | Gereksinim | Kaynak | Kod | Doğrulama |
|---|---|---|---|---|
| BLD-01 | Kritik olaylarda kurala göre role e-posta gönderilir; tekrar engellenir; kurallar doğrulanır ve kapatılabilir; gönderim arayüzü bekletmez | İç gereksinim | `cockpit_ai/notify.py` | `tests/test_notify.py::test_emit_sends_to_role_and_dedupes`, `tests/test_notify.py::test_rules_validation_and_disable`, `tests/test_notify.py::test_post_runs_in_background` |
| BLD-02 | Gönderim hatası kayda geçer; bildirim kutusunda görünür ve onaylanır; süresinde onaylanmayan bildirim üst kademeye iletilir | İç gereksinim | `cockpit_ai/notify.py` | `tests/test_notify.py::test_send_failure_is_recorded`, `tests/test_notify.py::test_inbox_visibility_and_ack`, `tests/test_notify.py::test_escalation_after_timeout` |
| BLD-03 | Sunucu kipinde e-postayı sunucu gönderir; SMTP parolası yalnızca sunucuda; çevrimdışı istek sonradan işlenir ve iletilir; anonim bildirim anonim kalır | İç gereksinim | `cockpit_ai/server/app.py`, `cockpit_ai/notify.py` | `tests/test_server.py::test_notifications_are_sent_by_server`, `tests/test_server.py::test_offline_notification_request_and_escalation`, `tests/test_server.py::test_anonymous_safety_notification_stays_anonymous`, `tests/test_notify.py::test_smtp_password_kept_and_auth_error` |
| BLD-04 | E-posta adresi doğrulanır; denetim kaydında ve yetkisiz görüntüleyicide maskelenir | KVKK (veri en aza indirme) | `cockpit_ai/accounts.py`, `cockpit_ai/server/rules.py` | `tests/test_notify.py::test_email_field_validated_and_masked_in_audit`, `tests/test_server.py::test_staff_emails_masked_for_non_admins` |

## Kimlik ve erişim

| No | Gereksinim | Kaynak | Kod | Doğrulama |
|---|---|---|---|---|
| ERS-01 | PIN özetle saklanır (PBKDF2); zayıf PIN reddedilir; sıfırlanan ve süresi dolan PIN değiştirilmelidir | İç güvenlik gereksinimi | `cockpit_ai/accounts.py` | `tests/test_cockpit_ai.py::test_pin_is_hashed_and_login_works`, `tests/test_cockpit_ai.py::test_weak_pins_rejected`, `tests/test_cockpit_ai.py::test_reset_pin_forces_change`, `tests/test_security.py::test_pin_expiry_forces_change` |
| ERS-02 | Hatalı denemelerde hesap politikadaki süre kadar kilitlenir (sunucu kipinde sunucuda); kilit açma amaçlı doğrulama giriş sayılmaz | İç güvenlik gereksinimi | `cockpit_ai/accounts.py`, `cockpit_ai/policy.py` | `tests/test_cockpit_ai.py::test_lockout_after_failed_attempts`, `tests/test_security.py::test_store_uses_policy_lockout`, `tests/test_security.py::test_unlock_purpose_does_not_count_as_login`, `tests/test_server.py::test_lockout_is_server_side`, `tests/test_server.py::test_admin_unlock_reset_and_revoke_user_on_server` |
| ERS-03 | Rol tabanlı yetki ve en az yetki ilkesi; yönetici tüm izinlere sahip; siber güvenlik rolünün kapsamı sınırlı; son yönetici silinemez | İç güvenlik gereksinimi | `cockpit_ai/permissions.py`, `cockpit_ai/accounts.py` | `tests/test_cockpit_ai.py::test_rbac_least_privilege`, `tests/test_cockpit_ai.py::test_last_admin_protected`, `tests/test_security.py::test_admin_has_every_permission_and_roles_are_known`, `tests/test_security.py::test_cybersecurity_scope_is_limited` |
| ERS-04 | Erişim politikası doğrulanır ve her değişikliği denetim kaydına yazılır; mesai dışı aralığı gece yarısını aşabilir; istasyon izin listesi uygulanır | İç güvenlik gereksinimi | `cockpit_ai/policy.py` | `tests/test_security.py::test_policy_validation_and_audit`, `tests/test_security.py::test_policy_off_hours_wraps_midnight`, `tests/test_security.py::test_workstation_allowlist_blocks_other_stations`, `tests/test_foureyes.py::test_policy_field_validation` |
| ERS-05 | Oturumlar izlenir, uzaktan sonlandırılabilir ve azami süreden sonra geçersizdir | İç güvenlik gereksinimi | `cockpit_ai/sessions.py`, `cockpit_ai/server/app.py` | `tests/test_security.py::test_session_lifecycle_and_revoke`, `tests/test_security.py::test_session_expiry`, `tests/test_server.py::test_session_open_heartbeat_revoke`, `tests/test_server.py::test_admin_unlock_reset_and_revoke_user_on_server` |
| ERS-06 | Dört göz ilkesi: ilkeyi açmak, rol değişikliği, hesap silme ve politika değişikliği ikinci yetkilinin onayını ister (sunucuda da) | İç güvenlik gereksinimi | `cockpit_ai/accounts.py`, `cockpit_ai/policy.py`, `cockpit_ai/server/app.py` | `tests/test_foureyes.py::test_enabling_requires_two_authorised_people`, `tests/test_foureyes.py::test_role_change_needs_second_admin`, `tests/test_foureyes.py::test_delete_and_policy_change_need_cosign`, `tests/test_server.py::test_four_eyes_enforced_on_server` |
| ERS-07 | Görüşme kaydı zincirlidir; personel yalnızca yetkisi kadarını görür, tümünü yalnızca yönetici okur | İç güvenlik gereksinimi | `cockpit_ai/comms.py`, `cockpit_ai/server/rules.py` | `tests/test_security.py::test_comms_visibility_and_chain`, `tests/test_security.py::test_only_admin_reads_all_comms` |
| ERS-08 | Köprü yalnızca geri döngü adresinde, anahtarla çalışır; güvenlik duvarı (IP, uç nokta, istek sınırı), anahtar yenileme ve acil kilit; 64 KB gövde sınırı, bozuk istek reddi | İç güvenlik gereksinimi | `cockpit_ai/bridge.py`, `cockpit_ai/firewall.py` | `tests/test_cockpit_ai.py::test_bridge_health_and_auth`, `tests/test_security.py::test_firewall_rules`, `tests/test_security.py::test_bridge_token_rotation_and_lockdown`, `tests/test_cockpit_ai.py::test_bridge_rejects_bad_input` |

## Kayıt bütünlüğü

| No | Gereksinim | Kaynak | Kod | Doğrulama |
|---|---|---|---|---|
| KYT-01 | Kayıtlar hash zincirlidir; değiştirme ve silme doğrulamada ortaya çıkar (sunucuda zincir başıyla birlikte) | İç güvenlik gereksinimi | `cockpit_ai/audit.py`, `cockpit_ai/store.py`, `cockpit_ai/server/db.py` | `tests/test_cockpit_ai.py::test_audit_chain_detects_tampering`, `tests/test_cockpit_ai.py::test_audit_chain_detects_deletion`, `tests/test_server.py::test_server_detects_tampering` |
| KYT-02 | Eşzamanlı eklemede zincir bozulmaz | İç gereksinim | `cockpit_ai/server/db.py` | `tests/test_server.py::test_concurrent_appends_keep_chain` |
| KYT-03 | Denetim kaydı CSV olarak dışa aktarılır | İç gereksinim | `cockpit_ai/audit.py` | `tests/test_security.py::test_audit_csv_export` |
| KYT-04 | Denetim kaydından tehdit bulguları üretilir | İç gereksinim | `cockpit_ai/threats.py` | `tests/test_security.py::test_threat_rules` |
| KYT-05 | Program dosyaları taban çizgisiyle karşılaştırılır; taban çizgisi yoksa bu bildirilir | İç güvenlik gereksinimi | `cockpit_ai/integrity.py` | `tests/test_security.py::test_integrity_baseline_detects_changes`, `tests/test_security.py::test_integrity_without_baseline` |

## Merkezi sunucu

| No | Gereksinim | Kaynak | Kod | Doğrulama |
|---|---|---|---|---|
| SRV-01 | Kimlik doğrulama sunucuda yapılır; istemciye PIN özeti gitmez (eski önbellek de temizlenir); ilk kurulum yalnızca hiç hesap yokken | İç güvenlik gereksinimi | `cockpit_ai/server/app.py`, `cockpit_ai/server/rules.py` | `tests/test_server.py::test_bootstrap_login_and_sanitized_accounts`, `tests/test_server.py::test_old_cache_with_pin_hashes_is_sanitized` |
| SRV-02 | Tanımsız istasyon anahtarı reddedilir; sağlık ucu veritabanı durumunu bildirir | İç gereksinim | `cockpit_ai/server/app.py`, `cockpit_ai/server/cli.py` | `tests/test_server.py::test_health_and_bad_station_key`, `tests/test_server.py::test_health_reports_database_and_cli_healthcheck` |
| SRV-03 | Yetki sunucuda denetlenir: belgeler korunur, okuma kapsamı uygulanır, rol değişikliği hemen geçerli olur, kapatılan hesap erişimini yitirir, eşzamanlı değişiklik birbirini ezmez | İç güvenlik gereksinimi | `cockpit_ai/server/app.py`, `cockpit_ai/server/rules.py`, `cockpit_ai/server/db.py` | `tests/test_server.py::test_documents_guarded_on_server`, `tests/test_server.py::test_read_scope_own_vs_all`, `tests/test_server.py::test_role_change_applies_immediately`, `tests/test_server.py::test_disabled_account_loses_access`, `tests/test_server.py::test_document_version_conflict` |
| SRV-04 | Kayıt sahipliği sunucuda: kayıt başka personel adına yazılamaz, zincir alanları sunucuda hesaplanır; istasyona özel aktörler yalnızca istasyon anahtarıyla | İç güvenlik gereksinimi | `cockpit_ai/server/app.py`, `cockpit_ai/server/rules.py` | `tests/test_server.py::test_records_cannot_be_forged`, `tests/test_server.py::test_station_only_and_login_required` |
| SRV-05 | Oturum jetonu istasyona bağlıdır, azami ömrü vardır; çıkıştan sonra, uydurulmuş veya silinen hesaba aitse reddedilir | İç güvenlik gereksinimi | `cockpit_ai/server/app.py`, `cockpit_ai/server/db.py` | `tests/test_server.py::test_token_bound_to_station`, `tests/test_server.py::test_token_expires_even_without_session`, `tests/test_server.py::test_token_reuse_after_logout_or_account_removal` |
| SRV-06 | PIN doğrulama amaçları ayrıdır: ekran kilidi ve PIN değişikliği yalnızca kendi PIN'i, vardiya devri devralanın PIN'i | İç güvenlik gereksinimi | `cockpit_ai/server/app.py` | `tests/test_server.py::test_verify_purposes` |
| SRV-07 | Çevrimdışı çalışma: kayıtlar kuyruğa alınır ve işaretlenerek gönderilir (kuyruğun sahibinden başka personel adına yazılamaz); çevrimdışı giriş ve kilit açma yalnızca politikadaki süre içinde; politikayla kapatılabilir; çevrimdışı hata türü ayrıdır | İç gereksinim | `cockpit_ai/store.py`, `cockpit_ai/accounts.py`, `cockpit_ai/server/app.py` | `tests/test_server.py::test_offline_spool_marks_records`, `tests/test_server.py::test_offline_login_and_unlock`, `tests/test_server.py::test_offline_login_disabled_by_policy`, `tests/test_server.py::test_offline_error_type`, `tests/test_server.py::test_spool_cannot_claim_another_actor` |
| SRV-08 | Giriş hız sınırı: istasyon ve ağ adresi başına hatalı PIN, ağ adresi başına geçersiz istasyon anahtarı; zaman penceresi ve engel süresi | İç güvenlik gereksinimi | `cockpit_ai/server/limits.py` | `tests/test_server.py::test_failure_limiter_window_and_block`, `tests/test_server.py::test_station_login_rate_limit`, `tests/test_server.py::test_address_and_station_key_rate_limit` |
| SRV-09 | İstek gövdesi 2 MB ile sınırlıdır (parçalı aktarımda da) | İç güvenlik gereksinimi | `cockpit_ai/server/app.py` | `tests/test_server.py::test_chunked_body_is_limited` |
| SRV-10 | Veri deposu istasyon ayarını izler; sunucu kendini istasyon ayarı üzerinden çağırmaz; istek bağlamı sızmaz; arka plan iş parçacıkları sunucu deposunu kullanır | İç gereksinim | `cockpit_ai/store.py`, `cockpit_ai/server/db.py` | `tests/test_server.py::test_get_store_follows_station_config`, `tests/test_server.py::test_server_never_calls_itself_through_station_config`, `tests/test_server.py::test_server_context_does_not_leak`, `tests/test_server.py::test_process_store_fallback` |
| SRV-11 | Geçiş: tek istasyonlu kurulumdan ve 4.x sunucusundan aktarma; SQLite'tan PostgreSQL'e | İç gereksinim | `cockpit_ai/server/db.py`, `cockpit_ai/server/cli.py`, `cockpit_ai/server/backup.py` | `tests/test_server.py::test_import_local`, `tests/test_server.py::test_import_from_v4_server`, `tests/test_backup.py::test_sqlite_to_postgresql_migration` |
| SRV-12 | Yedek ve geri yükleme: dosya özetleri ve zincirler doğrulanır, kurcalanmış yedek reddedilir, bozuk zincir yedeğe alınmaz | İç gereksinim | `cockpit_ai/server/backup.py` | `tests/test_backup.py::test_backup_and_restore_roundtrip`, `tests/test_backup.py::test_tampered_backup_is_rejected`, `tests/test_backup.py::test_broken_chain_is_not_backed_up` |
| SRV-13 | Sunucu durumu (veritabanı, zincirler, istasyonlar, oturumlar, yedek, engeller, uyarılar) yetkiliye ve komut satırında gösterilir | İç gereksinim | `cockpit_ai/server/status.py`, `cockpit_ai/server/app.py`, `cockpit_ai/server/cli.py` | `tests/test_server.py::test_admin_status_shows_blocks_and_requires_permission`, `tests/test_server.py::test_admin_status_and_cli_status` |
| SRV-14 | İstemci denetimi: sürüm ve program özeti bildirilir; kurcalama işaretleri ve taban çizgisi sapması kayda geçer; en düşük sürüm ve `enforce` kipi uygulanır | İç güvenlik gereksinimi | `cockpit_ai/client_guard.py`, `cockpit_ai/server/clientcheck.py` | `tests/test_client_guard.py::test_digest_and_version_helpers`, `tests/test_client_guard.py::test_tamper_signs`, `tests/test_client_guard.py::test_baseline_deviation_is_a_sign`, `tests/test_client_guard.py::test_policy_judgement`, `tests/test_client_guard.py::test_outdated_client_cannot_log_in`, `tests/test_client_guard.py::test_tampered_client_reported_then_enforced`, `tests/test_client_guard.py::test_tamper_signs_reach_the_audit_log`, `tests/test_client_guard.py::test_python_e_flag_silences_env_signs` |

## Kurulum ve işletme

Gerçek makinelerde, her gönderimde GitHub Actions ile denenir.

| No | Gereksinim | Kaynak | Kod | Doğrulama |
|---|---|---|---|---|
| KUR-01 | Bilgisayar geneli istasyon ayarı kullanıcı ayarına üstün gelir; bozuksa program açılmaz | İç güvenlik gereksinimi | `cockpit_ai/paths.py`, `gokvatan/ui/mainwindow.py` | `tests/test_client_guard.py::test_machine_wide_station_config` |
| KUR-02 | Sunucu ayarları ortam dosyasından okunabilir; ilk yöneticinin PIN'i standart girdiden (kabuk kodlamalarına dayanıklı) okunur | İç gereksinim | `cockpit_ai/server/cli.py` | `tests/test_backup.py::test_env_file_loading`, `tests/test_backup.py::test_pin_from_stdin_tolerates_shell_encodings` |
| KUR-03 | Windows istasyon ve sunucu kurulumu: program personele salt okunur, hizmet LOCAL SERVICE ile otomatik başlar, gizli dosyalar yalnızca yönetici ve hizmet hesabına okunur, hizmet durdurulur, kaldırmada veri korunur | İç gereksinim | `deploy/windows/install-client.ps1`, `deploy/windows/install-server.ps1` | CI: `windows-kurulum.ps1` |
| KUR-04 | Linux istasyon ve sunucu kurulumu: systemd hizmeti yetkisiz kullanıcıyla, sıkılaştırılmış; TLS ile oturum; istasyon kaldırılınca sunucu çalışmaya devam eder | İç gereksinim | `deploy/linux/install-client.sh`, `deploy/linux/install-server.sh`, `deploy/linux/gokvatan-server.service` | CI: `linux-kurulum.sh` |
| KUR-05 | Docker ile sunucu ve PostgreSQL: yetkisiz kullanıcı, salt okunur kök, sağlık denetimi, uçtan uca oturum | İç gereksinim | `Dockerfile`, `docker-compose.yml` | CI: `docker-kurulum.sh` |
| KUR-06 | Program özeti Windows ve Linux kurulumlarında aynıdır (istemci denetiminde tek onaylı özet) | İç gereksinim | `.gitattributes`, `cockpit_ai/client_guard.py` | CI: `.github/workflows/test.yml` (özet karşılaştırma işi) |
| KUR-07 | Sunucu komut satırı: istasyon tanımlama, listeleme ve iptal; ilk yönetici (yalnızca hiç hesap yokken); zincir doğrulama; durum; yedek, yedek denetimi ve yalnızca boş veritabanına geri yükleme | İç gereksinim | `cockpit_ai/server/cli.py` | `tests/test_backup.py::test_cli_administration_commands` |

## Arayüz

Sanal ekranda (Linux, `xvfb-run`) her gönderimde çalışan duman testleri; arayüzdeki her yakalanmamış hata testi
düşürür. Görsel tasarımın kendisi ekran görüntüleriyle elle denetlenir.

| No | Gereksinim | Kaynak | Kod | Doğrulama |
|---|---|---|---|---|
| ARY-01 | Her rol yalnızca yetkili olduğu modülleri görür; her modül sayfası hatasız açılır; giriş penceresiyle oturum açılır | İç gereksinim (en az yetki) | `gokvatan/ui/mainwindow.py`, `cockpit_ai/ui.py` | `tests/test_gui.py::test_every_module_opens_for_every_role` |
| ARY-02 | Uçuş planı, operasyon, asistan, görüşme kaydı, kurum, yazıcı, açılış ve istasyon pencereleri açılır; emniyet araçları (yakıt, METAR, divert, trafik, kuş, FTL, motor) hesap yapar | İç gereksinim | `gokvatan/ui/dialogs.py`, `gokvatan/ui/safety.py`, `gokvatan/ui/station.py`, `gokvatan/ui/printing.py` | `tests/test_gui.py::test_main_dialogs_and_tools_open` |
| ARY-03 | Sunucu kipinde giriş penceresiyle sunucuya oturum açılır; güvenlik merkezinde sunucu durumu ve zincir doğrulaması çalışır; oturum kapatılır | İç gereksinim | `gokvatan/ui/security.py`, `cockpit_ai/store.py` | `tests/test_gui.py::test_server_mode_login_and_security_center` |
| ARY-04 | Sunucu bağlantısı geri gelince açık sayfa kendiliğinden yeniden okunur (çevrimdışıyken boş açılan liste dolar) | İç gereksinim (QC 5.3) | `gokvatan/ui/mainwindow.py`, `cockpit_ai/store.py` | `tests/test_gui.py::test_reconnect_refreshes_open_page` |
| ARY-05 | 1366×768 ve 1280×720 ekranda operasyon konsolunun işlem düğmeleri (acil durum / divert dahil) pencere içinde kalır | İç gereksinim (QC A-1) | `gokvatan/ui/mainwindow.py` | `tests/test_gui.py::test_console_layout_small_screen_and_data_blocks` |
| ARY-06 | Haritada veri blokları birbirine ve başka iz sembollerine binmez; yeniden çizimde yer değiştirmez; operatör bloğu sürükleyerek taşıyabilir, taşınan blok yerinde kalır | ICAO Doc 4444 / Doc 8126 ATC ekran ilkeleri (okunabilirlik), QC A-2 | `gokvatan/ui/scope.py` | `tests/test_gui.py::test_console_layout_small_screen_and_data_blocks` |
| ARY-07 | Gözetim verisi arayüzde: kayıttan oynatılan izler haritada ve trafik listesinde; planla eşleşmeyen iz SSR koduyla gösterilir; acil durum uyarısı listelenir; planı olmayan izde plan işlemleri kapalıdır; tüm modüller canlı kaynakla açılır; kaynak penceresinden simülasyona dönülür | İç gereksinim | `gokvatan/ui/mainwindow.py`, `gokvatan/ui/scope.py`, `gokvatan/ui/trafficsrc.py` | `tests/test_gui.py::test_live_traffic_from_recording` |

## Belgeler

| No | Gereksinim | Kaynak | Kod | Doğrulama |
|---|---|---|---|---|
| DOC-01 | Bu belgedeki ve tehdit modelindeki test, betik ve dosya başvuruları geçerlidir; her test bir gereksinime bağlıdır; gereksinim numaraları tekildir ve her gereksinimin doğrulaması vardır | Sertifikasyona hazırlık | `tests/test_traceability.py` | `tests/test_traceability.py::test_references_point_to_existing_files_and_tests`, `tests/test_traceability.py::test_every_test_is_traced`, `tests/test_traceability.py::test_requirements_are_unique_and_verified` |
| DOC-02 | Ürün sürümü tek kaynaktan gelir (`pyproject.toml` = `gokvatan/__init__.py`); sunucu, istemci denetimi ve yedek manifestosu bu değeri kullanır | Yapılandırma yönetimi | `gokvatan/__init__.py`, `pyproject.toml` | `tests/test_gokvatan.py::test_version_has_a_single_source` |
| DOC-03 | Test kapsamı her gönderimde ölçülür, raporlanır ve grup başına alt sınırın altına düşmez | Sertifikasyona hazırlık | `.github/scripts/kapsam_raporu.py`, `docs/TEST_KAPSAMI.md` | CI: `.github/workflows/test.yml` (Linux, Python 3.12) |
