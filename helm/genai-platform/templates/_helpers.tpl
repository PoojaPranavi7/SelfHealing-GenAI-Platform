{{/*
Expand the chart name.
*/}}
{{- define "genai-platform.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Fully qualified name, trimmed to 63 characters for DNS.
*/}}
{{- define "genai-platform.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Chart name and version, used by the standard Helm label.
*/}}
{{- define "genai-platform.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Labels shared by every object in this chart.
*/}}
{{- define "genai-platform.labels" -}}
helm.sh/chart: {{ include "genai-platform.chart" . }}
{{ include "genai-platform.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Labels used to select the gateway pods. Kept stable across upgrades.
*/}}
{{- define "genai-platform.selectorLabels" -}}
app.kubernetes.io/name: {{ include "genai-platform.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Labels for the vLLM server. Distinct from the gateway selector.
*/}}
{{- define "genai-platform.vllm.selectorLabels" -}}
app.kubernetes.io/name: vllm
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Labels shared by the vLLM Deployment and Service.
*/}}
{{- define "genai-platform.vllm.labels" -}}
helm.sh/chart: {{ include "genai-platform.chart" . }}
{{ include "genai-platform.vllm.selectorLabels" . }}
app.kubernetes.io/component: vllm
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Service account. An empty name uses the release fullname when this chart creates it.
*/}}
{{- define "genai-platform.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "genai-platform.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}
