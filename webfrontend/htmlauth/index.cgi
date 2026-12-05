#!/usr/bin/perl
# TeslaFi2MQTT – settings and status page (LoxBerry plugin)
use strict;
use warnings;
use utf8;
use CGI;
use JSON;
use LoxBerry::System;
use LoxBerry::Web;

my $cgi     = CGI->new;
my $cfgfile = "$lbpconfigdir/teslafi2mqtt.json";
my $state   = "$lbpdatadir/state.json";
my $logfile = "$lbplogdir/teslafi2mqtt.log";
my $lang    = lblanguage() || 'en';
$lang = 'en' unless $lang =~ /^(de|cs)$/;

my %T = (
  en => { title => 'TeslaFi2MQTT', settings => 'Settings', enabled => 'Enabled', mode => 'Connection',
          mode_auto => 'Automatic (MCP first, then classic API)', mode_mcp => 'TeslaFi MCP token (read-only)',
          mode_api => 'Classic TeslaFi API token', token => 'Token', token_keep => 'leave empty to keep the stored token',
          token_set => 'stored', token_none => 'not set', vehicle => 'Vehicle (optional)',
          vehicle_hint => 'TeslaFi vehicle_id (MCP) or VIN (classic API); empty = default vehicle',
          interval => 'Poll interval (s)', topic => 'MQTT base topic', home => 'Home location name(s)',
          home_hint => 'TeslaFi tagged location, comma separated', loglevel => 'Log level', save => 'Save',
          saved => 'Saved. The service picks up the change within a few seconds.', status => 'Status',
          last => 'Last poll', ok => 'OK', err => 'Error', source => 'Source', mqtt => 'MQTT', values => 'Published values',
          nostate => 'No data yet.', log => 'Log (last 40 lines)', help => 'Topics are published retained under the base topic and relayed to the Miniserver by the MQTT Gateway (subscription teslafi/#).' },
  de => { title => 'TeslaFi2MQTT', settings => 'Einstellungen', enabled => 'Aktiv', mode => 'Verbindung',
          mode_auto => 'Automatisch (zuerst MCP, dann klassische API)', mode_mcp => 'TeslaFi MCP-Token (nur lesend)',
          mode_api => 'Klassischer TeslaFi API-Token', token => 'Token', token_keep => 'leer lassen = gespeicherter Token bleibt',
          token_set => 'gespeichert', token_none => 'nicht gesetzt', vehicle => 'Fahrzeug (optional)',
          vehicle_hint => 'TeslaFi vehicle_id (MCP) oder VIN (klassische API); leer = Standardfahrzeug',
          interval => 'Abfrageintervall (s)', topic => 'MQTT Basis-Topic', home => 'Name(n) des Zuhause-Orts',
          home_hint => 'TeslaFi Tagged Location, durch Komma getrennt', loglevel => 'Loglevel', save => 'Speichern',
          saved => 'Gespeichert. Der Dienst übernimmt die Änderung in wenigen Sekunden.', status => 'Status',
          last => 'Letzte Abfrage', ok => 'OK', err => 'Fehler', source => 'Quelle', mqtt => 'MQTT', values => 'Gesendete Werte',
          nostate => 'Noch keine Daten.', log => 'Log (letzte 40 Zeilen)', help => 'Die Topics werden retained unter dem Basis-Topic gesendet und vom MQTT Gateway an den Miniserver weitergegeben (Subscription teslafi/#).' },
  cs => { title => 'TeslaFi2MQTT', settings => 'Nastavení', enabled => 'Zapnuto', mode => 'Připojení',
          mode_auto => 'Automaticky (nejdřív MCP, pak klasické API)', mode_mcp => 'TeslaFi MCP token (jen čtení)',
          mode_api => 'Klasický TeslaFi API token', token => 'Token', token_keep => 'prázdné = ponechat uložený token',
          token_set => 'uložený', token_none => 'není nastaven', vehicle => 'Vozidlo (nepovinné)',
          vehicle_hint => 'TeslaFi vehicle_id (MCP) nebo VIN (klasické API); prázdné = výchozí vozidlo',
          interval => 'Interval dotazů (s)', topic => 'Základní MQTT topic', home => 'Název místa „doma“',
          home_hint => 'pojmenované místo v TeslaFi, více oddělit čárkou', loglevel => 'Úroveň logu', save => 'Uložit',
          saved => 'Uloženo. Služba změnu převezme během pár sekund.', status => 'Stav',
          last => 'Poslední dotaz', ok => 'OK', err => 'Chyba', source => 'Zdroj', mqtt => 'MQTT', values => 'Odeslané hodnoty',
          nostate => 'Zatím žádná data.', log => 'Log (posledních 40 řádků)', help => 'Topicy se posílají jako retained pod základním topicem a MQTT Gateway je předává do Miniserveru (odběr teslafi/#).' },
);
my $t = $T{$lang};

sub esc { my $s = shift // ''; $s =~ s/&/&amp;/g; $s =~ s/</&lt;/g; $s =~ s/>/&gt;/g; $s =~ s/"/&quot;/g; return $s; }

sub read_json {
  my $f = shift;
  return {} unless -e $f;
  open(my $fh, '<:raw', $f) or return {};
  local $/; my $c = <$fh>; close $fh;
  my $d = eval { decode_json($c) };
  return $d || {};
}

my $cfg = read_json($cfgfile);
my $msg = '';

if (($cgi->request_method // '') eq 'POST' && ($cgi->param('save') // '') ne '') {
  my %new = %$cfg;
  $new{enabled}    = $cgi->param('enabled') ? JSON::true : JSON::false;
  my $mode = $cgi->param('mode') // 'auto';
  $new{mode}       = ($mode =~ /^(auto|mcp|api)$/) ? $mode : 'auto';
  my $tok = $cgi->param('token') // '';
  $tok =~ s/^\s+|\s+$//g;
  $new{token}      = $tok if $tok ne '';
  my $veh = $cgi->param('vehicle_id') // ''; $veh =~ s/[^A-Za-z0-9]//g;
  $new{vehicle_id} = $veh;
  my $iv = int($cgi->param('interval') // 60); $iv = 30 if $iv < 30; $iv = 3600 if $iv > 3600;
  $new{interval}   = $iv;
  my $tp = $cgi->param('topic') // 'teslafi'; $tp =~ s/[^A-Za-z0-9_\/-]//g; $tp = 'teslafi' if $tp eq '';
  $new{topic}      = $tp;
  my $hn = $cgi->param('home_names') // 'Home'; $hn =~ s/^\s+|\s+$//g;
  $new{home_names} = $hn;
  my $ll = int($cgi->param('loglevel') // 6); $ll = 6 unless $ll =~ /^(3|4|6|7)$/;
  $new{loglevel}   = $ll;
  my $tmp = "$cfgfile.tmp";
  if (open(my $fh, '>:raw', $tmp)) {
    print $fh JSON->new->pretty->canonical->encode(\%new);
    close $fh;
    chmod 0600, $tmp;
    rename $tmp, $cfgfile;
    $cfg = \%new;
    # keep the MQTT Gateway subscription in line with the topic
    if (open(my $sf, '>', "$lbpconfigdir/mqtt_subscriptions.cfg")) { print $sf "$tp/#\n"; close $sf; }
    $msg = $t->{saved};
  } else {
    $msg = "ERROR: cannot write $cfgfile";
  }
}

my $st = read_json($state);

LoxBerry::Web::lbheader($t->{title}, 'https://github.com/lubosstrejcek/LoxBerry-Plugin-TeslaFi2MQTT', '');

my $sel = sub { my ($v) = @_; return (($cfg->{mode} // 'auto') eq $v) ? ' selected' : ''; };
my $lsel = sub { my ($v) = @_; return (($cfg->{loglevel} // 6) == $v) ? ' selected' : ''; };
my $tokstate = ($cfg->{token} // '') ne '' ? $t->{token_set} : $t->{token_none};
my $checked = ($cfg->{enabled} // 1) ? ' checked' : '';

print qq{<style>.tf td{padding:4px 8px;vertical-align:top}.tf th{text-align:left;padding:4px 8px}.ok{color:#2a7}.bad{color:#c33}.hint{color:#777;font-size:0.85em}</style>\n};
print qq{<p class="ok"><b>} . esc($msg) . qq{</b></p>\n} if $msg;
print qq{<h2>} . esc($t->{settings}) . qq{</h2>
<form method="post" data-ajax="false">
<table class="tf">
<tr><td>$t->{enabled}</td><td><input type="checkbox" name="enabled" value="1"$checked data-role="none"></td></tr>
<tr><td>$t->{mode}</td><td><select name="mode" data-role="none">
  <option value="auto"}.$sel->('auto').qq{>} . esc($t->{mode_auto}) . qq{</option>
  <option value="mcp"}.$sel->('mcp').qq{>} . esc($t->{mode_mcp}) . qq{</option>
  <option value="api"}.$sel->('api').qq{>} . esc($t->{mode_api}) . qq{</option></select></td></tr>
<tr><td>$t->{token}</td><td><input type="password" name="token" value="" autocomplete="new-password" size="40" data-role="none"> <span class="hint">($tokstate – } . esc($t->{token_keep}) . qq{)</span></td></tr>
<tr><td>$t->{vehicle}</td><td><input type="text" name="vehicle_id" value="} . esc($cfg->{vehicle_id}) . qq{" size="20" data-role="none"> <span class="hint">} . esc($t->{vehicle_hint}) . qq{</span></td></tr>
<tr><td>$t->{interval}</td><td><input type="number" name="interval" min="30" max="3600" value="} . esc($cfg->{interval} // 60) . qq{" data-role="none"></td></tr>
<tr><td>$t->{topic}</td><td><input type="text" name="topic" value="} . esc($cfg->{topic} // 'teslafi') . qq{" data-role="none"></td></tr>
<tr><td>$t->{home}</td><td><input type="text" name="home_names" value="} . esc($cfg->{home_names} // 'Home') . qq{" data-role="none"> <span class="hint">} . esc($t->{home_hint}) . qq{</span></td></tr>
<tr><td>$t->{loglevel}</td><td><select name="loglevel" data-role="none">
  <option value="3"}.$lsel->(3).qq{>3 error</option><option value="4"}.$lsel->(4).qq{>4 warning</option>
  <option value="6"}.$lsel->(6).qq{>6 info</option><option value="7"}.$lsel->(7).qq{>7 debug</option></select></td></tr>
</table>
<p><button type="submit" name="save" value="1" data-role="none">} . esc($t->{save}) . qq{</button></p>
</form>
<h2>} . esc($t->{status}) . qq{</h2>
<p class="hint">} . esc($t->{help}) . qq{</p>
};

if (!%$st) {
  print '<p>' . esc($t->{nostate}) . "</p>\n";
} else {
  my $cls = $st->{ok} ? 'ok' : 'bad';
  print qq{<table class="tf">
<tr><td>$t->{last}</td><td>} . esc($st->{time}) . qq{</td></tr>
<tr><td>TeslaFi</td><td class="$cls">} . ($st->{ok} ? $t->{ok} : $t->{err} . ': ' . esc($st->{error})) . qq{</td></tr>
<tr><td>$t->{source}</td><td>} . esc($st->{source}) . qq{</td></tr>
<tr><td>$t->{mqtt}</td><td class="} . (($st->{mqtt} // '') eq 'ok' ? 'ok' : 'bad') . qq{">} . esc($st->{mqtt}) . qq{</td></tr>
</table>
<h3>} . esc($t->{values}) . qq{</h3>
<table class="tf"><tr><th>Topic</th><th>Value</th></tr>
};
  my $v = $st->{values} || {};
  my $base = esc($cfg->{topic} // 'teslafi');
  for my $k (sort keys %$v) {
    print '<tr><td>' . $base . '/' . esc($k) . '</td><td>' . esc($v->{$k}) . "</td></tr>\n";
  }
  print "</table>\n";
}

print '<h2>' . esc($t->{log}) . "</h2>\n<pre style=\"font-size:0.8em;white-space:pre-wrap\">";
if (open(my $lf, '<:encoding(UTF-8)', $logfile)) {
  my @l = <$lf>; close $lf;
  @l = @l[-40 .. -1] if @l > 40;
  print esc(join('', @l));
}
print "</pre>\n";

LoxBerry::Web::lbfooter();
