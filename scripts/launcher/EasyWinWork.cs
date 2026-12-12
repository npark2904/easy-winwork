// EasyWinWork 실행 파일(런처). 하는 일은 하나: app\python\pythonw.exe 로 프로그램을 띄우고 바로 끝난다.
// 빌드: scripts/build_app_zip.py 가 Windows 기본 포함 컴파일러(csc.exe)로 만든다. 별도 설치 불필요.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Windows.Forms;

[assembly: AssemblyTitle("EasyWinWork")]
[assembly: AssemblyProduct("EasyWinWork")]
[assembly: AssemblyDescription("업무 프로그램 조작 도우미")]
[assembly: AssemblyVersion("1.0.0.0")]

static class Launcher
{
    static string Quote(string s)
    {
        if (s.Length > 0 && s.IndexOfAny(new[] { ' ', '\t', '"' }) < 0) return s;
        return "\"" + s.Replace("\"", "\\\"") + "\"";
    }

    [STAThread]
    static int Main(string[] args)
    {
        string top = AppDomain.CurrentDomain.BaseDirectory;
        string app = Path.Combine(top, "app");
        string py = Path.Combine(app, "python", "pythonw.exe");
        if (!File.Exists(py))
        {
            MessageBox.Show("프로그램 부품(app 폴더)을 찾을 수 없습니다.\n압축을 완전히 푼 폴더에서 실행해 주세요.\n\n" + app,
                "EasyWinWork", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        var sb = new StringBuilder("-m easywinwork gui");
        foreach (string a in args) sb.Append(' ').Append(Quote(a));
        var psi = new ProcessStartInfo(py, sb.ToString());
        psi.WorkingDirectory = app;
        psi.UseShellExecute = false;
        psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        psi.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
        try { Process.Start(psi); }
        catch (Exception e)
        {
            MessageBox.Show("실행하지 못했습니다.\n" + e.Message, "EasyWinWork", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        return 0;
    }
}
