// GitHub App Hub - Executável portátil para Microsoft Windows (.exe)
// Compilado automaticamente pelo GitHub Actions (csc.exe /target:winexe)
// Abre o GitHub App Hub em janela própria dedicada (sem barras do navegador), sem instalar nada.
using System;
using System.Diagnostics;
using System.IO;

namespace GitHubAppHub
{
    internal static class Program
    {
        private const string HubUrl = "https://leonardogomessantoslaina.github.io/gh-app-hub/";

        [STAThread]
        private static void Main()
        {
            string[] candidates = new[]
            {
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "Microsoft", "Edge", "Application", "msedge.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Microsoft", "Edge", "Application", "msedge.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Google", "Chrome", "Application", "chrome.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "Google", "Chrome", "Application", "chrome.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Google", "Chrome", "Application", "chrome.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "BraveSoftware", "Brave-Browser", "Application", "brave.exe")
            };

            string profileDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "GitHubAppHub",
                "WebProfile"
            );

            foreach (string exe in candidates)
            {
                if (!string.IsNullOrEmpty(exe) && File.Exists(exe))
                {
                    try
                    {
                        var psi = new ProcessStartInfo
                        {
                            FileName = exe,
                            Arguments = string.Format("--app=\"{0}\" --user-data-dir=\"{1}\" --window-size=1220,820", HubUrl, profileDir),
                            UseShellExecute = false
                        };
                        Process.Start(psi);
                        return;
                    }
                    catch
                    {
                        // Tenta próximo navegador compatível
                    }
                }
            }

            // Fallback: abre no navegador padrão do Windows
            try
            {
                Process.Start(new ProcessStartInfo { FileName = HubUrl, UseShellExecute = true });
            }
            catch
            {
                // Ignora erro silenciosamente
            }
        }
    }
}
