fn main() {
    gpui_platform::application().run(|cx| {
        herdr_shell::init(cx);
    });
}
