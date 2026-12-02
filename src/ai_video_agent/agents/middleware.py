from langchain.agents.middleware import wrap_model_call

@wrap_model_call 
def observe_model_call(request, handler):
    """观察每次模型调用，不改变请求和响应内容。"""
    message_count = len(request.state.get("messages", []))
    print(f"[middleware] 即将调用模型，当前消息数: {message_count}")
    response = handler(request) 
    print(f"[middleware] 模型调用完成")
    return response
